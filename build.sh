#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
project_root="$PWD"
tool_root="${FIRETV_TOOLS_DIR:-$project_root/tools}"
export JAVA_HOME="$tool_root/jdk-21.0.13+9/Contents/Home"
export PATH="$JAVA_HOME/bin:$PATH"
android_tools="$tool_root/android-15"
android_jar="$tool_root/android-34-ext12/android.jar"
mkdir -p build/classes build/dex build/generated
"$android_tools/aapt2" compile --dir res -o build/resources.zip
"$android_tools/aapt2" link -o build/resources.apk -I "$android_jar" --manifest AndroidManifest.xml --java build/generated --min-sdk-version 26 --target-sdk-version 30 build/resources.zip
find src build/generated -name '*.java' > build/sources.txt
javac --release 8 -Xlint:-options -classpath "$android_jar" -d build/classes @build/sources.txt
find build/classes -name '*.class' > build/classes.txt
"$android_tools/d8" --lib "$android_jar" --min-api 26 --output build/dex @build/classes.txt
cp build/resources.apk build/unsigned.apk
(cd build/dex && zip -q -u ../unsigned.apk classes.dex)
"$android_tools/zipalign" -f 4 build/unsigned.apk build/aligned.apk
if [ ! -f build/multiview.keystore ]; then
    keytool -genkeypair -keystore build/multiview.keystore -storepass android -keypass android -alias multiview -keyalg RSA -keysize 2048 -validity 10000 -dname 'CN=Amogh Multiview Local Build'
fi
"$android_tools/apksigner" sign --ks build/multiview.keystore --ks-pass pass:android --ks-key-alias multiview --out build/multiview.apk build/aligned.apk
"$android_tools/apksigner" verify build/multiview.apk
echo "Built $project_root/build/multiview.apk"
