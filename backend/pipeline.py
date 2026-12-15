"""Independent source decoders feeding a constant-clock hardware encoder."""
from collections import deque
import os
import subprocess
import threading
import time
import numpy as np


def tiles(n):
    if n == 1:
        return [(0, 0, 1920, 1080)]
    if n == 2:
        return [(0, 0, 960, 1080), (960, 0, 960, 1080)]
    if n == 3:
        return [(0, 0, 960, 540), (960, 0, 960, 540), (0, 540, 1920, 540)]
    return [(0, 0, 960, 540), (960, 0, 960, 540), (0, 540, 960, 540), (960, 540, 960, 540)]


class Source:
    def __init__(self, ffmpeg, url, width, height, log):
        self.ffmpeg, self.url, self.width, self.height, self.log = ffmpeg, url, width, height, log
        self.frame = None
        self.audio = bytearray()
        self.audio_lock = threading.Lock()
        self.proc = None
        self.closed = False
        self.frames = 0
        self.last_frame = 0
        self.hardware = True
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def read_audio(self, fd):
        with os.fdopen(fd, 'rb', buffering=0) as pipe:
            while not self.closed:
                data = pipe.read(3840)
                if not data:
                    return
                with self.audio_lock:
                    self.audio.extend(data)
                    # Retain at most 200 ms; a selected channel starts near its current picture.
                    if len(self.audio) > 38400:
                        del self.audio[:-38400]

    def pcm(self, size):
        with self.audio_lock:
            data = bytes(self.audio[:size])
            del self.audio[:size]
        return data + bytes(size - len(data))

    def run(self):
        size = self.width * self.height * 3 // 2
        while not self.closed:
            audio_read, audio_write = os.pipe()
            cmd = [self.ffmpeg, '-hide_banner', '-nostdin', '-loglevel', 'warning', '-re', '-threads', '2']
            if self.hardware:
                cmd += ['-hwaccel', 'videotoolbox']
            cmd += ['-fflags', '+genpts+discardcorrupt', '-protocol_whitelist', 'https,http,tls,tcp,crypto', '-allowed_extensions', 'm3u8,ts,m4s,mp4,aac,key', '-allowed_segment_extensions', 'ts,m4s,mp4,aac', '-extension_picky', '0', '-rw_timeout', '12000000', '-reconnect', '1', '-reconnect_streamed', '1', '-reconnect_delay_max', '3', '-i', self.url]
            cmd += ['-map', '0:v:0', '-vf', f'fps=30,scale={self.width}:{self.height}:force_original_aspect_ratio=increase,crop={self.width}:{self.height},setsar=1', '-an', '-c:v', 'rawvideo', '-threads:v', '1', '-pix_fmt', 'yuv420p', '-f', 'rawvideo', 'pipe:1', '-map', '0:a:0', '-vn', '-ac', '2', '-ar', '48000', '-f', 's16le', f'pipe:{audio_write}']
            start_frames = self.frames
            try:
                with open(self.log, 'ab') as log:
                    self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log, pass_fds=(audio_write,))
                os.close(audio_write)
                reader = threading.Thread(target=self.read_audio, args=(audio_read,), daemon=True)
                reader.start()
                while not self.closed:
                    data = self.proc.stdout.read(size)
                    if len(data) != size:
                        break
                    self.frame = data
                    self.frames += 1
                    self.last_frame = time.monotonic()
                self.proc.stdout.close()
                self.terminate()
                reader.join(timeout=2)
            except OSError:
                for fd in (audio_write, audio_read):
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            if self.frames == start_frames:
                self.hardware = False
            if not self.closed:
                time.sleep(2)

    def terminate(self):
        proc = self.proc
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    def stop(self):
        self.closed = True
        self.terminate()
        self.thread.join(timeout=3)


class Pipeline:
    def __init__(self, ffmpeg, urls, audio, output):
        self.closed = False
        self.audio = audio
        self.positions = tiles(len(urls))
        self.sources = [Source(ffmpeg, url, w, h, output / f'input{i}.log') for i, (url, (x, y, w, h)) in enumerate(zip(urls, self.positions))]
        self.output = output
        self.started = time.monotonic()
        self.video_frames = 0
        audio_read, audio_write = os.pipe()
        self.audio_write = audio_write
        self.log = (output / 'encoder.log').open('wb')
        cmd = [ffmpeg, '-hide_banner', '-nostdin', '-loglevel', 'warning', '-stats_period', '2', '-progress', str(output / 'progress.txt'), '-thread_queue_size', '64', '-f', 'rawvideo', '-pixel_format', 'yuv420p', '-video_size', '1920x1080', '-framerate', '30', '-i', 'pipe:0', '-thread_queue_size', '64', '-f', 's16le', '-ar', '48000', '-ac', '2', '-i', f'pipe:{audio_read}', '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'h264_videotoolbox', '-b:v', '6000k', '-maxrate', '6500k', '-bufsize', '12000k', '-g', '60', '-keyint_min', '60', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-f', 'hls', '-hls_time', '2', '-hls_list_size', '8', '-hls_delete_threshold', '4', '-hls_flags', 'delete_segments+independent_segments+temp_file', '-hls_segment_filename', str(output / 'seg%07d.ts'), str(output / 'live.m3u8')]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.log, pass_fds=(audio_read,))
        os.close(audio_read)
        self.video_thread = threading.Thread(target=self.video_loop, daemon=True)
        self.audio_thread = threading.Thread(target=self.audio_loop, daemon=True)
        self.video_thread.start()
        self.audio_thread.start()

    def video_loop(self):
        y = np.full((1080, 1920), 16, dtype=np.uint8)
        u = np.full((540, 960), 128, dtype=np.uint8)
        v = np.full((540, 960), 128, dtype=np.uint8)
        tick = time.monotonic()
        try:
            while not self.closed:
                for source, (x, yy, w, h) in zip(self.sources, self.positions):
                    data = source.frame
                    if data is None:
                        continue
                    frame = np.frombuffer(data, dtype=np.uint8)
                    luma = w * h
                    chroma = luma // 4
                    y[yy:yy+h, x:x+w] = frame[:luma].reshape(h, w)
                    u[yy//2:(yy+h)//2, x//2:(x+w)//2] = frame[luma:luma+chroma].reshape(h//2, w//2)
                    v[yy//2:(yy+h)//2, x//2:(x+w)//2] = frame[luma+chroma:].reshape(h//2, w//2)
                self.proc.stdin.write(y.tobytes() + u.tobytes() + v.tobytes())
                self.video_frames += 1
                tick += 1 / 30
                time.sleep(max(0, tick - time.monotonic()))
                if time.monotonic() - tick > 0.5:
                    tick = time.monotonic()
        except (OSError, ValueError):
            pass

    def audio_loop(self):
        tick = time.monotonic()
        try:
            with os.fdopen(self.audio_write, 'wb', buffering=0) as pipe:
                while not self.closed:
                    # Drain every source at the same clock to keep all audio close to its video.
                    samples = [source.pcm(3840) for source in self.sources]
                    pipe.write(samples[min(self.audio, len(samples) - 1)])
                    tick += .02
                    time.sleep(max(0, tick - time.monotonic()))
                    if time.monotonic() - tick > .5:
                        tick = time.monotonic()
        except (OSError, ValueError):
            pass

    def health(self):
        now = time.monotonic()
        return [{'frames': s.frames, 'lastFrameAge': round(now - s.last_frame, 1) if s.last_frame else None, 'hardwareDecode': s.hardware} for s in self.sources]

    def replace_source(self, index, url):
        old = self.sources[index]
        x, y, w, h = self.positions[index]
        new = Source(old.ffmpeg, url, w, h, self.output / f'input{index}.log')
        new.frame = old.frame  # Hold the previous picture while the new channel opens.
        self.sources[index] = new
        old.stop()

    def stop(self):
        self.closed = True
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.video_thread.join(timeout=2)
        self.audio_thread.join(timeout=2)
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        for source in self.sources:
            source.stop()
        self.log.close()
