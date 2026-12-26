"""No argument lists the breaks. A name plants that one and prints the test that has to notice."""
import sys
mode = "App/Pendant/Samples/SampleMode.swift"
breaks = {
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
