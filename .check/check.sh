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
  # A new simulator loads its Mac for minutes after it has booted.
  xcrun simctl bootstatus "$id" -b > /dev/null
  for wait in $(seq 1 12); do [ "$(sysctl -n vm.loadavg | awk '{print ($2 < 15)}')" = 1 ] && break; sleep 10; done; uptime
}
watch() { # <log> <folder>: what the app does whenever the test stands still
  mkdir -p "$2"; local n=0 before=-1 same=0 size
  while sleep 2; do
    size=$(stat -f %z "$1" 2>/dev/null || echo 0)
    if [ "$size" = "$before" ] && [ "$size" -gt 0 ]; then same=$((same + 1)); else same=0; before=$size; fi
    if [ $same = 5 ] && [ $n -lt 12 ]; then
      n=$((n + 1)); { date -u; uptime; tail -4 "$1" | cut -c1-300; } > "$2/$n.txt"
      xcrun simctl io "$id" screenshot "$2/$n.png" > /dev/null 2>&1 &
      for p in $(pgrep -f '/(Pendant|Wordfob).app/(Pendant|Wordfob)'); do sample "$p" 2 -file "$2/$n-app-$p.sample" > /dev/null 2>&1; done
    fi
  done
}
tests() { # <folder> <name> <arguments...>
  local folder=$1 name=$2; shift 2
  watch "$RUNNER_TEMP/$name.log" "out/$name-stalls" & local watcher=$!
  (cd "$folder" && xcodebuild test-without-building -project Pendant.xcodeproj -scheme Pendant -configuration ${config:-Debug} -destination "id=$id" -derivedDataPath dd -parallel-testing-enabled NO -collect-test-diagnostics never -resultBundlePath "$RUNNER_TEMP/$name.xcresult" "$@" > "$RUNNER_TEMP/$name.log" 2>&1)
  local code=$?; kill $watcher 2>/dev/null; gzip -c "$RUNNER_TEMP/$name.log" > "out/$name.log.gz"
  { echo "== $name: exit $code"; grep -E "Test [Cc]ase.*(passed|failed)|error: |^LOOK |Executed .* tests" "$RUNNER_TEMP/$name.log" | cut -c1-900; } | tee -a out/log.txt
  xcrun xcresulttool export attachments --path "$RUNNER_TEMP/$name.xcresult" --output-path "out/$name" > /dev/null 2>&1
  python3 - "out/$name" <<'P'
import json,os,sys,re
d=sys.argv[1]
if os.path.exists(d+'/manifest.json'):
  for t in json.load(open(d+'/manifest.json')):
    for a in t['attachments']:
      f=d+'/'+a['exportedFileName']; n=re.sub(r'_\d+_[0-9A-F-]{36}','',a['suggestedHumanReadableName'])
      if os.path.exists(f): os.rename(f,d+'/'+n) if n.endswith(('.png','.mp4')) or 'tree' in n else os.remove(f)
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
package)
  f="--package-path PendantKit --filter SampleRecordingsTests"
  for n in $(seq 1 10); do swift test $f 2>&1 | grep -E "✘|Test run with|error:" | tee -a out/log.txt; [ ${PIPESTATUS[0]} = 0 ] || failed=1; done
  python3 .check/break.py recap-of-another-day; swift test $f 2>&1 | grep -E "✘|Test run with|error:" | tee -a out/log.txt
  [ ${PIPESTATUS[0]} != 0 ] || { echo "NOT CAUGHT: recap-of-another-day" | tee -a out/log.txt; failed=1; } ;;
old)
  # Release first: it refuses the http address that the stand-in server's test leaves in the Keychain.
  export config=Release; build .; tests . old-release -only-testing:PendantUITests/SampleUITests/testTriesEveryFeatureWithoutAPendantOrAServer || failed=1
  export config=Debug; build .; tests . old -only-testing:PendantUITests/SampleUITests/testSamplesStayApartFromTheRecordingsAndTheServer -only-testing:PendantUITests/SummaryUITests/testAnActionItemOfADayPlaysTheSecondItWasSaid || failed=1; kept ;;
all)
  xcrun simctl ui "$id" appearance dark; xcrun simctl shutdown "$id"; xcrun simctl boot "$id"
  build .; tests . all || failed=1 ;;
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
back)
  build .; tests . back -only-testing:PendantUITests/BackUITests || failed=1 ;;
main)
  git checkout -q origin/main -- App PendantKit; git clean -fdq App; rm -f App/PendantUITests/{Back,Sample}UITests.swift; rm -rf App/Pendant/Samples
  git checkout -q origin/main -- .; git apply .check/back.patch; git status --short | head
  build .; tests . main -only-testing:PendantUITests/SummaryUITests/testAnActionItemOfADayPlaysTheSecondItWasSaid || failed=1 ;;
probe)
  for v in main ours point; do
    git checkout -q HEAD -- App PendantKit Pendant.xcodeproj
    if [ $v = main ]; then git worktree add -q before origin/main; f=before; else f=.; fi
    cp .check/probe.py /tmp/probe.py; (cd $f && python3 /tmp/probe.py $v); build $f
    tests $f "probe-$v" -only-testing:PendantUITests/SummaryUITests/testAnActionItemOfADayPlaysTheSecondItWasSaid || failed=1
  done ;;
loop-*)
  v=${part#loop-}
  if [ $v = main ]; then git worktree add -q before origin/main; f=before; else f=.; fi
  cp .check/BackProbe.swift $f/App/Pendant/; cp .check/BackProbeUITests.swift $f/App/PendantUITests/
  python3 - $f/App/Pendant/PendantApp.swift <<'P'
import sys
p=sys.argv[1]; t=open(p).read(); a="        SharedFiles.removeAll()\n"; assert t.count(a)==1
open(p,'w').write(t.replace(a, a+"        BackProbe.start()\n"))
P
  build $f; TEST_RUNNER_VERSION=$v TEST_RUNNER_MINUTES=${minutes:-20} tests $f "loop-$v" -only-testing:PendantUITests/BackProbeUITests || failed=1 ;;
line-*)
  find App/PendantUITests -name '*UITests.swift' -delete
  cp .check/PicturesUITests.swift App/PendantUITests/
  build .
  for n in $(seq 1 ${part#line-}); do yes > /dev/null & done
  for t in 1 2 3; do tests . "line$t" || failed=1; done
  pkill yes ;;
suite-*)
  # A new iOS 26 simulator stays light until it restarts.
  [ -z "$dark" ] || { xcrun simctl ui "$id" appearance dark; xcrun simctl shutdown "$id"; xcrun simctl boot "$id"; }
  only=(); for d in ${part#suite-}; do only+=("-only-testing:PendantUITests/$d"); done
  build .; tests . suite "${only[@]}" || failed=1 ;;
esac
exit $failed
