# Five-minute walkthrough

Start the native model with `make server`, then start the app in another terminal with `make demo`. Check `make smoke` before giving anyone the keyboard. The three built-in reports are actual local outputs on synthetic histories. They are accessible even if live inference is unavailable.

| Time | Action | What to look for |
| --- | --- | --- |
| 0:00–0:45 | Open [the mixed audit](http://127.0.0.1:8000/demo/mixed). | The operator promised an update by 14:00. The customer asked again at 14:25. No substantive update was visible by the 14:30 cutoff. Check the operation and other channels before replying. No message has been sent. |
| 0:45–1:30 | Open the case, restore the whole chat, then use the two tags at message 7. | One message belongs to a transfer and a rent payment. The request for an amount belongs to only one goal. There are 50 messages and 51 memberships. The other two transfer requests occurred on different dates. |
| 1:30–2:15 | Return to findings and open the late reply. Expand the calculation. | At 10:11 the agent was addressing rent. The promised transfer update was due at 10:30 and arrived at 10:47. Scoring the very next agent message would hide the 17-minute delay. This is elapsed time in the conversation. |
| 2:15–3:15 | Open [the transfer cohort](http://127.0.0.1:8000/demo/finance), inspect the counterexample and remove the initial number in the editor. Start the run. | Eight transfer status cases received an agent reply. Six had one reference at first contact. Three of those six had a later request for the same field. Check the changed numerator and denominator after the single chat is reprocessed. Pilot an existing-number field, measuring repeats per 100 eligible cases and wrong-order links. |
| 3:15–4:00 | Open [the rental map](http://127.0.0.1:8000/demo/rental?view=flow) and expand the first transition. | A real failure is inspectable. In chats 5 and 6 the quoted word means passport. The model grouped it with a driving licence. Literal grounding can pass while the semantics fail. Expand the raw keys and jump to a message. |
| 4:00–5:00 | Open [the benchmark](http://127.0.0.1:8000/benchmarks) and [experiment history](http://127.0.0.1:8000/benchmarks/development). | Compare each source with one case per chat. Distinguish assignment, event extraction, deterministic rules and end-to-end outcomes. Inspect support sizes, rejected inputs and latency. Development examples were visible while changing prompts. Test cases remained held out until the freeze. |

Actual latency varies. If an edit is still running, keep that tab open and continue in another. Use [the upload page](http://127.0.0.1:8000/upload) with a de-identified CSV or the bundled four-message [text example](../fixtures/understory-chat.txt). Inspect the role and message counts before starting. Delete the private report afterwards.

## Interview questions

- **What does a verified claim mean?** The cited turn exists and the arithmetic reconciles with a validated extraction. A person must still review the underlying classification. No hidden bank state, financial loss or causal impact can be established from a chat alone.
- **Why did an event disappear?** Inspect the case filter, exact citation and observation cutoff. The calculation view separates excluded chats, unmatched evidence, missing time and unsupported deadlines.
- **How could this improve operations?** Pre-register one intervention, the eligible population, primary outcome and a wrong-recipient guardrail. Compare like periods or randomized eligible cases, measuring data completeness. A lower observed repeat rate alone does not prove a better process.
- **Where is the audit trail?** Follow the report manifest to its commit and file hashes. Regenerate the datasets locally with the pinned source revisions and compare aggregate counts. Raw third-party histories and model responses are outside Git.
