"""No argument lists the breaks. A name plants that one and prints the test that has to notice."""
import sys
mode = "App/Pendant/Samples/SampleMode.swift"
breaks = {
    "samples-in-the-real-cache": (mode, ".followsSummaries(in: samples.recordings.transcripts)", ".followsSummaries()", "testSamplesStayApartFromTheRecordingsAndTheServer"),
    "recap-of-another-day": ("PendantKit/Sources/SampleRecordings/SampleServer.swift", "let first = entries[0].startedAt", "let first = entries[2].startedAt", "everySampleHasATitleAndItsDayARecap"),
    "real-app-readable": (mode, "accessibilityElementsHidden = isCovered", "accessibilityElementsHidden = false", "testSamplesStayApartFromTheRecordingsAndTheServer"),
    "real-recordings-shown": (mode, "        .environment(samples.model)\n", "", "testSamplesStayApartFromTheRecordingsAndTheServer"),
    "shared-among-the-real": ("App/Pendant/AppModel.swift", "samples?.folder ?? .shared }", ".shared }", "testSamplesStayApartFromTheRecordingsAndTheServer"),
    "opened-one-is-picked": ("App/Pendant/Sharing/SelectingRecordings.swift", "        picked = []\n        withAnimation { editMode = .active }", "        withAnimation { editMode = .active }", "testSamplesStayApartFromTheRecordingsAndTheServer"),
    "no-line-saying-samples": (mode, "            SampleBanner()\n", "", "testTriesEveryFeatureWithoutAPendantOrAServer"),
}
if len(sys.argv) == 1:
    print(*breaks)
else:
    path, old, new, test = breaks[sys.argv[1]]
    text = open(path).read()
    assert text.count(old) == 1, sys.argv[1]
    open(path, "w").write(text.replace(old, new))
    print(test)
