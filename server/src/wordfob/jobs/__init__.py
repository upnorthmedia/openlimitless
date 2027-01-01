"""One module per kind of job, named after the kind: jobs/transcribe.py handles "transcribe".

    def run(conn: Connection, job: Job) -> bool | None

The worker commits what run leaves uncommitted together with the job's completion, or drops
both if the job has gone to another worker. A run may commit earlier work itself. Commit or
roll back before slow work, so no transaction stays open through it. Any exception means
another try, so a run has to be safe to repeat. Only queue.GivenUp means none, for work that would take as
long and end the same way.

Long work goes a part at a time: a run saves one part and returns True to be run again for the
rest. Its tries then start over, and jobs of quicker kinds get their turn in between.

    def gave_up(conn: Connection, job: Job, error: str) -> None

Optional. Called in the transaction that marks the job failed after its last try.

    def retried(conn: Connection, job: Job) -> None

Optional. Called in the transaction that queues a failed job again because someone asked for it. It
takes back what gave_up marked as failed, so that run does not pass over it and people see it waiting.

    slow = True

Optional. For jobs that take minutes: they wait until no other kind has a job due.
A higher number waits for the lower ones too: summaries are 2, so they never hold up transcripts.
Chapters for the summaries from before there were any are 5. Transcripts made again wait until the recaps
are done (`after` in queue.enqueue), because somebody is still waiting for everything else.
"""
