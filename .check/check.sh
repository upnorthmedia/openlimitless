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
final)
  suspended=BackupUITests/testGoesOnWhileTheAppIsSuspended
  build .
  tests . suspended-10 $(only $suspended) -test-iterations 10 || failed=1
  tests . reads-10 $(only $reads) -test-iterations 10 || failed=1
  # A slow computer on purpose: 4 more seconds between hearing the word and the look at the mark.
  file=App/PendantUITests/TranscriptUITests.swift
  slow() { python3 - <<'P'
p='App/PendantUITests/TranscriptUITests.swift'; s=open(p).read(); k='named: "Playing from a word")\n'; assert s.count(k)==1
open(p,'w').write(s.replace(k, k+"        try await Task.sleep(for: .seconds(4))\n"))
P
  }
  slow; build .; tests . slow-new $(only $reads) || failed=1
  git show HEAD~2:$file > $file; slow; build .
  tests . slow-old $(only $reads) && { echo "NOT CAUGHT: slow-old" | tee -a out/log.txt; failed=1; }
  # An app whose mark never leaves the line that was tapped.
  git checkout -q $file
  sed -i '' 's/ && player.milliseconds < segment.endMs$//' App/Pendant/Transcripts/TranscriptLines.swift; git diff --stat | tee -a out/log.txt; build .
  tests . stuck-mark $(only $reads) && { echo "NOT CAUGHT: stuck-mark" | tee -a out/log.txt; failed=1; } ;;
esac
exit $failed
