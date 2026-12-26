p = "App/Pendant/Samples/SampleMode.swift"
s = open(p).read()
old = "            .accessibilityHidden(samples.shown != nil)\n"
assert s.count(old) == 1
s = s.replace(old, """            .onChange(of: samples.shown != nil) { _, isCovered in
                for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
                    for window in scene.windows { window.rootViewController?.view.accessibilityElementsHidden = isCovered }
                }
            }
""")
open(p, "w").write(s)
