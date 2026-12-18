export const meta = {
  name: 'haiku-bench',
  description: 'Haiku readers answer bench sheets with known answers (python/lean/haikubench.py) so a version of the Haiku review can be measured before it is fanned out',
  phases: [{ title: 'Read', detail: 'one Haiku agent per bench sheet: read it, write its answer file' }],
}
// The owner, 2026-12-07: "create the ultimate haiku powered pipeline that detects issues that would get us sued ... Don't fan out the haiku workers until the pipeline is amazing".
// Args: { run: 'r01', from: 0, to: 149, kind: 'check' | 'defend' | 'followup' | 'write' | 'judge' (write/judge read python/lean/work/writebench/RUN) }. Launch from the repo root after `haikubench.py sheets RUN PROMPT`.
const RUN = args?.run
const FROM = args?.from ?? 0
const TO = args?.to ?? 0
const KIND = args?.kind ?? 'check'
const DIR = (KIND === 'write' || KIND === 'judge') ? `python/lean/work/writebench/${RUN}` : `python/lean/work/haikubench/${RUN}`
const pad = (n) => String(n).padStart(3, '0')
const prompt = (n) => KIND === 'write'
  ? `You are a careful summary writer. Your whole job: read the file ${DIR}/wsheet_${pad(n)}.txt with the Read tool (all of it), follow its instructions exactly, and write your answer to ${DIR}/wout_${pad(n)}.jsonl with the Write tool, in exactly the format the sheet gives. Use only Read and Write, and run no commands. Then reply with the single word done.`
  : KIND === 'judge'
  ? `You are a careful reviewer. Your whole job: read the file ${DIR}/jsheet_${pad(n)}.txt with the Read tool (all of it; use offset and limit for long parts), follow its JUDGE INSTRUCTIONS exactly, and write your answer to ${DIR}/jout_${pad(n)}.jsonl with the Write tool, in exactly the format the sheet gives. Use only Read and Write, and run no commands. Then reply with the single word done.`
  : KIND === 'followup'
  ? `You are a careful fact checker. Your whole job: read the file ${DIR}/fsheet_${pad(n)}.txt with the Read tool, follow its FOLLOW-UP CHECK instructions exactly (use the WebSearch tool for the searches it asks for), and write your answer to ${DIR}/fout_${pad(n)}.jsonl with the Write tool, in exactly the format the sheet gives. Use only Read, WebSearch and Write, and run no commands. Then reply with the single word done.`
  : KIND === 'check'
  ? `You are a careful reviewer. Your whole job: read the file ${DIR}/sheet_${pad(n)}.txt with the Read tool (all of it; use offset and limit for long parts), follow its CHECK INSTRUCTIONS exactly, and write your answer to ${DIR}/out_${pad(n)}.jsonl with the Write tool, in exactly the format the sheet gives. Use no other tools and run no commands. Then reply with the single word done.`
  : `You are a careful reviewer. Your whole job: read the file ${DIR}/dsheet_${pad(n)}.txt with the Read tool (all of it; use offset and limit for long parts), follow its DEFENDER INSTRUCTIONS exactly, and write your answer to ${DIR}/dout_${pad(n)}.jsonl with the Write tool, in exactly the format the sheet gives. Use no other tools and run no commands. Then reply with the single word done.`
const jobs = []
for (let n = FROM; n <= TO; n += 1) jobs.push(() => agent(prompt(n), { label: `bench ${RUN} ${KIND} ${n}`, phase: 'Read', model: 'haiku' }))
const res = await parallel(jobs)
return { run: RUN, done: res.filter(Boolean).length, of: jobs.length }
