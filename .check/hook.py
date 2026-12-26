# The before build needs the same way to make the saved recordings unreadable.
import sys
p = sys.argv[1]; s = open(p).read()
a = '''        #endif
        return .applicationSupportDirectory'''
assert s.count(a) == 1
open(p, 'w').write(s.replace(a, '''        if ProcessInfo.processInfo.arguments.contains("-StorageBroken") {
            let folder = URL.temporaryDirectory.appending(path: UUID().uuidString)
            try? FileManager.default.createDirectory(at: folder.appending(path: "pages.sqlite"), withIntermediateDirectories: true)
            return folder
        }
''' + a))
