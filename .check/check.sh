set -uo pipefail
mkdir -p out; failed=0; app=$(grep -m1 "PRODUCT_BUNDLE_IDENTIFIER = " Pendant.xcodeproj/project.pbxproj | sed "s/.*= //;s/;//;s/\"//g")
xcode=$(ls -d /Applications/Xcode_26*.app /Applications/Xcode_27*.app 2>/dev/null | grep -vi beta | sort -V | tail -1)
sudo xcode-select -s "$xcode"; xcodebuild -version | head -1
id=$(xcrun simctl list -j devices available | python3 -c "
import json, sys
found = [(r, d['name'], d['udid']) for r, ds in json.load(sys.stdin)['devices'].items() if '.iOS-$ios-' in r for d in ds if d['name'] in ('iPhone 16 Pro', 'iPhone 17 Pro')]
print(sorted(found)[-1], file=sys.stderr); print(sorted(found)[-1][2])")
xcrun simctl boot "$id"
build() { # <folder>
  (cd "$1" && xcodebuild build-for-testing -project Pendant.xcodeproj -scheme Pendant -configuration ${config:-Debug} -destination "id=$id" -derivedDataPath dd ARCHS=arm64 > build.log 2>&1) || { grep -E "error:|\*\*" "$1/build.log" | sort -u | head -30 | tee -a out/log.txt; exit 1; }
}
tests() { # <folder> <name> <arguments...>
  local folder=$1 name=$2; shift 2
  (cd "$folder" && xcodebuild test-without-building -project Pendant.xcodeproj -scheme Pendant -configuration ${config:-Debug} -destination "id=$id" -derivedDataPath dd -parallel-testing-enabled NO -collect-test-diagnostics never -resultBundlePath "$RUNNER_TEMP/$name.xcresult" "$@" > "$RUNNER_TEMP/$name.log" 2>&1)
  local code=$?
  { echo "== $name: exit $code"; grep -E "Test [Cc]ase.*(passed|failed)|error: |^LOOK |Executed .* tests" "$RUNNER_TEMP/$name.log" | cut -c1-900; } | tee -a out/log.txt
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
kept() { # what the app has on disk after the tests
  local data=$(xcrun simctl get_app_container "$id" "$app" data)
  { echo "== on disk"; echo "samples left: $(find "$data/tmp" -path '*Samples*' | wc -l)"
    db="$data/Library/Application Support/pages.sqlite"
    [ -f "$db" ] && sqlite3 "$db" "select 'saved pages of storage ' || storage_instance || ': ' || count(*) from page group by storage_instance"; } | tee -a out/log.txt
}
case "$part" in
once)
  build .; tests . samples -only-testing:PendantUITests/SampleUITests || failed=1; kept ;;
release)
  export config=Release; build .
  { echo "== in the Release build"; find dd/Build/Products/Release-iphonesimulator/Pendant.app -name '*.opuspackets' -o -name samples.json; } | tee -a out/log.txt
  tests . release -only-testing:PendantUITests/SampleUITests/testTriesEveryFeatureWithoutAPendantOrAServer || failed=1; kept ;;
repeats)
  build .; tests . repeats -only-testing:PendantUITests/${suite:-SampleUITests} -test-iterations ${times:-10} || failed=1; kept ;;
breaks)
  for n in ${breaks:-$(python3 .check/break.py)}; do
    git checkout -q App PendantKit; only=$(python3 .check/break.py "$n"); build .
    tests . "break-$n" "-only-testing:PendantUITests/SampleUITests/$only" && { echo "NOT CAUGHT: $n" | tee -a out/log.txt; failed=1; }
  done ;;
pictures)
  git worktree add -q before origin/main
  for f in . before; do
    find $f/App/PendantUITests -name '*UITests.swift' -delete
    cp .check/PicturesUITests.swift $f/App/PendantUITests/
    [ $f = . ] || cp App/PendantUITests/AppSteps.swift $f/App/PendantUITests/
  done
  xcrun simctl status_bar "$id" override --time 9:41 --batteryState charged --batteryLevel 100 --wifiBars 3 --cellularBars 4
  for f in ${folders:-.}; do
    build $f; w=after; [ $f = before ] && w=before
    for mode in light dark; do
      xcrun simctl ui "$id" appearance $mode
      TEST_RUNNER_WHICH=$w tests $f "$w-$mode-L" || failed=1
      TEST_RUNNER_WHICH=$w TEST_RUNNER_LARGEST=1 tests $f "$w-$mode-XXXL" || failed=1
    done
  done ;;
select)
  find App/PendantUITests -name '*UITests.swift' -delete
  cp .check/PicturesUITests.swift App/PendantUITests/
  xcrun simctl status_bar "$id" override --time 9:41 --batteryState charged --batteryLevel 100 --wifiBars 3 --cellularBars 4
  build .; tests . select-after || failed=1
  python3 .check/break.py opened-one-is-picked; build .; tests . select-before || failed=1 ;;
suite-*)
  # A new iOS 26 simulator stays light until it restarts.
  [ -z "$dark" ] || { xcrun simctl ui "$id" appearance dark; xcrun simctl shutdown "$id"; xcrun simctl boot "$id"; }
  only=(); for d in ${part#suite-}; do only+=("-only-testing:PendantUITests/$d"); done
  build .; tests . suite "${only[@]}" || failed=1 ;;
esac
exit $failed
