import sys
n,p=sys.argv[1:]
a,b={'plays':('playsAtOnce: true','playsAtOnce: false'),
'page':('{ question.ask(on: server) }','''{
            let asked = question.ask(on: server)
            await withTaskCancellationHandler { await asked.value } onCancel: { asked.cancel() }
        }'''),
'reason':('        case .refused(status: 424, _, let message): message\n','')}[n]
s=open(p).read(); assert s.count(a)==1; open(p,'w').write(s.replace(a,b))
