# Understory

**Understory separates overlapping requests in support chats.** It tracks each one across topic changes to spot missed deadlines and repeated questions.

The live demo uses a **JEV-like decision model**. Given a message and its context, the model assigns a probability to each available answer.

- **Which request does this message belong to?** A transfer, a rental, or a new issue?
- **What is the speaker doing?** Asking for an order number, promising an update, or providing one?

[**Try live chat**](https://gh0stwheel-labs.github.io/understory/en-live.html) · [**Попробовать на русском**](https://gh0stwheel-labs.github.io/understory/ru-live.html) · [Explore a sample report](https://gh0stwheel-labs.github.io/understory/en-mixed-process-0.html)

**No per-message API fees.** The model runs on your GPU and messages stay in the tab. Open Chrome with WebGPU and select **Download and run**.

**1.25 s vs 10.55 s per chat** in our [native benchmark](https://gh0stwheel-labs.github.io/understory/benchmarks/en.html#comparison). Across 100 synthetic chats, Qwen took 8.45× as long at the median but extracted events more accurately.

Try both roles. Ask to rent a car, then switch to the agent and request a photo of the driver's license. Add **Request a driver's license photo** as an action and see how the probabilities change for the same message.

![Understory turns a CSV of print shop chats into a process map, highlights a repeated request and exports the report](docs/images/printing.gif)

## Why track requests separately?

At 10:10 an agent promises a transfer update by **10:30**. Their next reply at 10:11 is about rent. The transfer update arrives at **10:47**. Counting the next reply would hide a 17-minute delay.

[Follow the exchange](https://gh0stwheel-labs.github.io/understory/en-mixed-chat-0.html#m9) in the sample report. Each finding links back to the original messages.

## Quickstart

To analyse your own files, run the app locally with Docker Compose. A separate model reads each complete chat. Understory then groups the steps into process maps and checks deadlines and repeat requests.

```sh
git clone https://github.com/gh0stwheel-labs/understory.git
cd understory
make up
```

Open [Upload chats](http://127.0.0.1:8787/upload) and try the [sample CSV](fixtures/custom-printing.csv). Use de-identified data. Run `make down` to stop.

[Engineering guide](docs/engineering.md) · [Benchmark results and limitations](docs/results.md) · [Privacy](docs/engineering.md#privacy-and-operations)
