set -uo pipefail
mkdir -p out; failed=0
xcode=$(ls -d /Applications/Xcode_26*.app /Applications/Xcode_27*.app 2>/dev/null | grep -vi beta | sort -V | tail -1)
sudo xcode-select -s "$xcode"; xcodebuild -version | head -1
id=$(xcrun simctl list -j devices available | python3 -c "
import json, sys
found = [(r, d['name'], d['udid']) for r, ds in json.load(sys.stdin)['devices'].items() if '.iOS-$ios-' in r for d in ds if d['name'] in ('iPhone 16 Pro', 'iPhone 17 Pro')]
print(sorted(found)[-1], file=sys.stderr); print(sorted(found)[-1][2])")
xcrun simctl boot "$id"
build() { # <folder>
  (cd "$1" && xcodebuild build-for-testing -project Pendant.xcodeproj -scheme Pendant -destination "id=$id" -derivedDataPath dd ARCHS=arm64 > build.log 2>&1) || { grep -E "error:|\*\*" "$1/build.log" | sort -u | head -30; exit 1; }
}
tests() { # <folder> <name> <arguments...>
  local folder=$1 name=$2; shift 2
  (cd "$folder" && xcodebuild test-without-building -project Pendant.xcodeproj -scheme Pendant -destination "id=$id" -derivedDataPath dd -parallel-testing-enabled NO -collect-test-diagnostics never -resultBundlePath "$RUNNER_TEMP/$name.xcresult" "$@" > "$RUNNER_TEMP/$name.log" 2>&1)
  local code=$?
  { echo "== $name: exit $code"; grep -E "Test [Cc]ase.*(passed|failed)|error: |Executed .* tests" "$RUNNER_TEMP/$name.log" | cut -c1-400; } | tee -a out/log.txt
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
ask=-only-testing:PendantUITests/TranscriptUITests/testAnswersAQuestionAndPlaysTheMomentItCameFrom
three() { tests . repeats $ask -test-iterations 3 || failed=1; }
T=App/PendantUITests/TranscriptUITests.swift
with_pictures() { cp $T "$RUNNER_TEMP/t.swift"; python3 .check/insert.py "$RUNNER_TEMP/t.swift" .check/pictures.swift; }
picture=-only-testing:PendantUITests/TranscriptUITests/testTakesPictures
case "$part" in
repeats)
  build .; three
  if [ "$ios" = 18 ]; then
    # The one look the first run did not finish.
    with_pictures; cp "$RUNNER_TEMP/t.swift" $T; build .
    xcrun simctl ui "$id" appearance dark; tests . after-dark-L $picture || failed=1
  else
    A=App/Pendant/Transcripts/AnswerView.swift; cp $A "$RUNNER_TEMP/whole.swift"
    for n in plays page reason; do
      cp "$RUNNER_TEMP/whole.swift" $A; python3 .check/break.py $n $A; build .
      tests . "break-$n" $ask && { echo "NOT CAUGHT: $n" | tee -a out/log.txt; failed=1; }
    done
  fi ;;
pictures)
  git worktree add -q before "$(git rev-parse HEAD~3)"; with_pictures
  for f in . before; do cp "$RUNNER_TEMP/t.swift" $f/$T; build $f; done
  for mode in light dark; do
    xcrun simctl ui "$id" appearance $mode
    for f in . before; do
      w=after; [ $f = before ] && w=before
      tests $f "$w-$mode-L" $picture || failed=1
      TEST_RUNNER_LARGEST=1 tests $f "$w-$mode-XXXL" $picture || failed=1
    done
  done ;;
same-*)
  # The steps of the run that failed: boot, build, then this test first on the simulator.
  at=.; [[ $part == same-main-* ]] && { at=before; git worktree add -q before "$(git rev-parse HEAD~3)"; }
  build $at
  tests $at refused -only-testing:PendantUITests/BackupUITests/testAPageTheServerRefusesIsReported || { failed=1; cp -R "$RUNNER_TEMP/refused.xcresult" out/; }
  [ "$part" = same-change-1 ] && { tests . transcripts -only-testing:PendantUITests/TranscriptUITests || failed=1; } ;;
compare)
  # The one backup test that failed first on a new simulator, on main and on this change, each time on an erased one.
  git worktree add -q before "$(git rev-parse HEAD~3)"
  build . ; build before
  for n in 1 2 3; do for f in before .; do
    w=change; [ $f = before ] && w=main
    xcrun simctl shutdown "$id"; xcrun simctl erase "$id"; xcrun simctl boot "$id"
    tests $f "$w-$n" -only-testing:PendantUITests/BackupUITests/testAPageTheServerRefusesIsReported
  done; done
  tests . change-warm -only-testing:PendantUITests/BackupUITests/testAPageTheServerRefusesIsReported
  tests before main-warm -only-testing:PendantUITests/BackupUITests/testAPageTheServerRefusesIsReported
  tests . transcripts -only-testing:PendantUITests/TranscriptUITests || failed=1 ;;
backup)
  build .; tests . backup -only-testing:PendantUITests/BackupUITests || failed=1
  # The app keeps the look the simulator was started in.
  xcrun simctl ui "$id" appearance dark; xcrun simctl shutdown "$id"; xcrun simctl boot "$id"; xcrun simctl bootstatus "$id" > /dev/null
  tests . dark-buttons -only-testing:PendantUITests/FilledButtonUITests || failed=1 ;;
esac
exit $failed
