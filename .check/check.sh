set -uo pipefail
mkdir -p out; failed=0
sudo xcode-select -s "$(ls -d /Applications/Xcode_26*.app /Applications/Xcode_27*.app 2>/dev/null | grep -vi beta | sort -V | tail -1)"
xcodebuild -version | tee -a out/log.txt
id=$(xcrun simctl list -j devices available | python3 -c "
import json, sys
print(sorted((r, d['udid']) for r, ds in json.load(sys.stdin)['devices'].items() if 'iOS' in r for d in ds if d['name'] == 'iPhone 17 Pro')[-1][1])")
xcrun simctl boot "$id"
build() { (cd "$1" && xcodebuild build-for-testing -project Pendant.xcodeproj -scheme Pendant -destination "id=$id" -derivedDataPath dd ARCHS=arm64 > build.log 2>&1) || { grep -E "error:|\*\*" "$1/build.log" | sort -u | tee -a out/log.txt; exit 1; }; }
tests() { # <folder> <name> <arguments...>
  local folder=$1 name=$2; shift 2
  (cd "$folder" && xcodebuild test-without-building -project Pendant.xcodeproj -scheme Pendant -destination "id=$id" -derivedDataPath dd -parallel-testing-enabled NO -collect-test-diagnostics never -resultBundlePath "$RUNNER_TEMP/$name.xcresult" "$@" > "$RUNNER_TEMP/$name.log" 2>&1)
  local code=$?
  { echo "== $name: exit $code"; grep -E "Test [Cc]ase.*(passed|failed|skipped)|error: |Executed .* tests" "$RUNNER_TEMP/$name.log" | cut -c1-400; } | tee -a out/log.txt
  xcrun xcresulttool export attachments --path "$RUNNER_TEMP/$name.xcresult" --output-path "out/$name" > /dev/null 2>&1
  return $code
}
only() { printf -- '-only-testing:PendantUITests/%s ' "$@"; }
link=ServerUITests/testALinkConnectsOnlyAfterAsking
reads=TranscriptUITests/testReadsTapsAWordAndSearches
says=TranscriptUITests/testSaysWhyThereIsNoTranscriptAndKeepsTheOnesItHas
case "$part" in
filled)
  build .
  # A new iOS 26.5 simulator can stay light until it restarts, as the test itself says.
  xcrun simctl ui "$id" appearance dark; xcrun simctl shutdown "$id"; xcrun simctl boot "$id"; xcrun simctl bootstatus "$id" > /dev/null
  tests . filled $(only FilledButtonUITests) || failed=1 ;;
suspended) build .; tests . suspended-10 $(only BackupUITests/testGoesOnWhileTheAppIsSuspended) -test-iterations 10 || failed=1 ;;
backup) build .; tests . backup $(only BackupUITests) || failed=1 ;;
rest) build .; tests . rest $(only FilledButtonUITests JourneyUITests LayoutUITests PendantUITests ServerUITests TranscriptUITests) || failed=1 ;;
reads)
  build .; tests . reads-10 $(only $reads) -test-iterations 10 || failed=1
  # The old order on purpose: the app has noticed before it leaves, so nothing waits for it to open again.
  python3 - <<'P'
p='App/PendantUITests/TranscriptUITests.swift'; s=open(p).read(); k='        other.revoke()\n'; assert s.count(k)==1
open(p,'w').write(s.replace(k, k+"""        XCTAssertTrue(app.staticTexts["Can't get the transcript"].waitForExistence(timeout: 15))
        XCUIDevice.shared.press(.home)
        app.activate()
"""))
P
  build .; tests . old-order $(only $reads) -test-iterations 3; true ;;
says)
  build .; tests . link-10 $(only $link) -test-iterations 10 || failed=1; tests . says-10 $(only $says) -test-iterations 10 || failed=1
  # The three tests have to fail in an app that still reads the old scheme.
  sed -i '' 's/case "wordfob":/case "openlimitless":/' PendantKit/Sources/ServerKit/ServerAddress.swift; git diff --stat | tee -a out/log.txt; build .
  for t in $link $reads $says; do tests . "broken-${t##*/}" $(only $t) && { echo "NOT CAUGHT: $t" | tee -a out/log.txt; failed=1; }; done ;;
pictures)
  python3 .check/not_a_server.py & server=$!
  git worktree add -q before "$(git rev-parse HEAD~2)"; cp App/PendantUITests/NamePictures.swift before/App/PendantUITests/
  xcrun simctl status_bar "$id" override --time 9:41 --batteryState charged --batteryLevel 100 --wifiBars 3 --cellularBars 4
  build before; TEST_RUNNER_APP_NAME=Pendant TEST_RUNNER_APP_SCHEME=openlimitless tests before before $(only NamePictures) || failed=1
  xcrun simctl uninstall "$id" dev.cody.pendant; xcrun simctl uninstall "$id" dev.cody.pendant.uitests.xctrunner
  build .; TEST_RUNNER_APP_NAME=Wordfob TEST_RUNNER_APP_SCHEME=wordfob tests . after $(only NamePictures) || failed=1
  kill $server ;;
esac
exit $failed
