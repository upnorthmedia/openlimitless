base=5c6bf3f21d5bf1642b9dd128405e6f4c68e178af
set -uo pipefail
mkdir -p out; failed=0
xcode=$(ls -d /Applications/Xcode_26*.app /Applications/Xcode_27*.app 2>/dev/null | grep -vi beta | sort -V | tail -1)
sudo xcode-select -s "$xcode"; xcodebuild -version | tee out/log.txt
id=$(xcrun simctl list -j devices available | python3 -c "
import json, sys
found = [(r, d['name'], d['udid']) for r, ds in json.load(sys.stdin)['devices'].items() if '.iOS-$ios-' in r for d in ds if d['name'] in ('iPhone 16 Pro', 'iPhone 17 Pro')]
print(sorted(found)[-1], file=sys.stderr); print(sorted(found)[-1][2])")
xcrun simctl list -j devices | grep -B3 -A3 "$id" | head -12
xcrun simctl boot "$id"; xcrun simctl bootstatus "$id" > /dev/null
xcrun simctl status_bar "$id" override --time 9:41
build() { # <folder>
  (cd "$1" && xcodebuild build-for-testing -project Pendant.xcodeproj -scheme Pendant -destination "id=$id" -derivedDataPath dd ARCHS=arm64 > build.log 2>&1) || { grep -E "error:|\*\*" "$1/build.log" | sort -u | head -30; exit 1; }
}
tests() { # <folder> <name> <arguments...>
  local folder=$1 name=$2; shift 2
  (cd "$folder" && xcodebuild test-without-building -project Pendant.xcodeproj -scheme Pendant -destination "id=$id" -derivedDataPath dd -parallel-testing-enabled NO -collect-test-diagnostics never -resultBundlePath "$RUNNER_TEMP/$name.xcresult" "$@" > "$RUNNER_TEMP/$name.log" 2>&1)
  local code=$?
  { echo "== $name: exit $code"; grep -E "Test [Cc]ase.*(passed|failed|skipped)|error: |Executed .* tests|^FRAME" "$RUNNER_TEMP/$name.log" | cut -c1-400; } | tee -a out/log.txt
  xcrun xcresulttool export attachments --path "$RUNNER_TEMP/$name.xcresult" --output-path "out/$name" > /dev/null 2>&1
  python3 - "out/$name" <<'P'
import json,os,sys,re
d=sys.argv[1]
if os.path.exists(d+'/manifest.json'):
  for t in json.load(open(d+'/manifest.json')):
    for a in t['attachments']:
      f=d+'/'+a['exportedFileName']; n=re.sub(r'_\d+_[0-9A-F-]{36}','',a['suggestedHumanReadableName'])
      if os.path.exists(f): os.rename(f,d+'/'+n) if n.endswith('.png') else os.remove(f)
P
  return $code
}
new=(-only-testing:PendantUITests/FilledButtonUITests/testALabelOnTwoLinesKeepsClearOfTheEdge -only-testing:PendantUITests/ReadabilityUITests)
capture=-only-testing:PendantUITests/CaptureUITests
app() { xcrun simctl get_app_container "$id" dev.cody.pendant data; }

prepare_before() {
  git worktree add -q before "$base"
  cp App/PendantUITests/{AppSteps,FilledButtonUITests,ReadabilityUITests}.swift before/App/PendantUITests/
  python3 .check/hook.py before/App/Pendant/AppModel.swift
  cp .check/CaptureUITests.swift before/App/PendantUITests/
}

# A new iOS 26.5 simulator saves a test's switch to dark and stays light until it is switched once from outside and restarted.
switch_once() {
  xcrun simctl ui "$id" appearance dark; xcrun simctl shutdown "$id"; xcrun simctl boot "$id"
  xcrun simctl bootstatus "$id" > /dev/null; xcrun simctl ui "$id" appearance light
  xcrun simctl status_bar "$id" override --time 9:41
}
switch_once
cp .check/CaptureUITests.swift App/PendantUITests/; prepare_before
# The old shape has to get past the first button for the second one's picture.
sed -i '' 's/, 48, /, 24, /' before/App/PendantUITests/FilledButtonUITests.swift
build .; build before
for f in before .; do
  w=after; [ $f = before ] && w=before
  xcrun simctl ui "$id" appearance light
  tests $f "$w-light-L-storage" $capture/testStorageBroken || failed=1
  xcrun simctl uninstall "$id" dev.cody.pendant
  xcrun simctl install "$id" $f/dd/Build/Products/Debug-iphonesimulator/Pendant.app
  xcrun simctl launch "$id" dev.cody.pendant > /dev/null; sleep 5; xcrun simctl terminate "$id" dev.cody.pendant
  sqlite3 "$(app)/Library/Application Support/pages.sqlite" "CREATE TRIGGER full BEFORE INSERT ON page BEGIN SELECT RAISE(ABORT, 'database or disk is full'); END;" || failed=1
  tests $f "$w-light-L-save" $capture/testSaveFails || failed=1
  xcrun simctl uninstall "$id" dev.cody.pendant
  rm -f /tmp/capture-break /tmp/capture-broken
  ( for _ in $(seq 600); do [ -e /tmp/capture-break ] && break; sleep 1; done
    sqlite3 "$(app)/Library/Application Support/pages.sqlite" "ALTER TABLE page RENAME TO page_gone;" && touch /tmp/capture-broken ) &
  tests $f "$w-playback" $capture/testPlaybackFails || failed=1
  wait; xcrun simctl uninstall "$id" dev.cody.pendant
  if tests $f "$w-new-tests" "${new[@]}"; then :; else [ $w = after ] && failed=1; fi
done
# The views that were already right.
xcrun simctl ui "$id" appearance dark; export TEST_RUNNER_LARGEST=1
tests . after-dark-XXXL-settings $capture/testSettings || failed=1
exit $failed
