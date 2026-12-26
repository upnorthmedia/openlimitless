import sys
p,q=sys.argv[1:]; s=open(p).read(); k='    func testSaysWhyThereIsNoTranscript'
assert s.count(k)==1; open(p,'w').write(s.replace(k,open(q).read()+k))
