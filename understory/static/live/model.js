// Text-only T-Decision choice. Keep this in sync with the pinned tdecision_adapter.py.
import { Wllama } from "./wllama.js";

export const bytes = 1055569792;
export const filename = "T-Decision-1-0.8B-Q5_K_M.gguf";
const revision = "03bbed48a65b0df9afcba4e767935ca888fa46e3";
const digest = "5d6545d682f3d1d586f5b5d0f1ebbc67e719d60a46aec83f497289393a0b2047";
export const source = `https://huggingface.co/t-tech/T-Decision-1-0.8B-GGUF/resolve/${revision}/${filename}`;
const cacheName = "understory-td-" + digest;
const context = 4096;
const asset = name => new URL(name, import.meta.url).href;

export async function supported() {
  const adapter = await navigator.gpu?.requestAdapter();
  return adapter && !adapter.info?.isFallbackAdapter && !!WebAssembly.Suspending;
}

export async function cached() {
  return !!(await globalThis.caches?.match(source, {cacheName}).catch(() => null));
}

export async function clearCache() {
  return caches.delete(cacheName);
}

async function weights(file, signal, progress) {
  const cache = await globalThis.caches?.open(cacheName).catch(() => null);
  const hit = !file && await cache?.match(source).catch(() => null);
  const local = file || (hit && await hit.blob());
  let stream = local?.stream();
  if (!stream) {
    const response = await fetch(source, {signal, credentials:"omit", referrerPolicy:"no-referrer"});
    if (!response.ok || !response.body) throw Error("download");
    stream = response.body;
  }
  // Hash the bytes as they arrive. Never place a partial download in the cache.
  const sha = await hashwasm.createSHA256();
  let size = 0;
  const check = new TransformStream({
    transform(chunk, controller) {
      size += chunk.byteLength;
      if (size > bytes) throw Error("digest");
      sha.update(chunk);
      progress(file || hit ? "checking" : "download", size);
      controller.enqueue(chunk);
    },
    flush() {
      if (size !== bytes || sha.digest() !== digest) throw Error("digest");
    }
  });
  let blob;
  try {
    const checked = stream.pipeThrough(check, {signal});
    if (local) {
      await checked.pipeTo(new WritableStream(), {signal});
      blob = local;
    } else {
      blob = await new Response(checked).blob();
    }
  } catch (e) {
    if (hit && !signal.aborted) await cache.delete(source);
    throw e;
  }
  signal.throwIfAborted();
  if (!hit && cache) {
    // A full cache must not prevent running a file we have already verified.
    await cache.put(source, new Response(blob)).catch(e => console.warn("Weight cache", e.name));
  }
  return blob;
}

const sorted = (_, v) => v && typeof v === "object" && !Array.isArray(v)
  ? Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v;

export function prompt(state, instructions, options, labels) {
  const lines = options.map(([, value], i) => labels[i] + ": " + value);
  return "<|im_start|>user\nDecide using the state below. Return only the label of the best option.\n" +
    "State:\n" + JSON.stringify(state, sorted) + "\nQuestion:\n" + instructions +
    "\nOptions:\n" + lines.join("\n") + "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n";
}

export function distribution(rows, ids) {
  const wanted = new Set(ids), scores = new Map();
  if (ids.length < 2 || ids.length !== wanted.size) throw Error("labels");
  for (const {id, logprob} of rows) {
    if (!wanted.has(id)) continue;
    if (scores.has(id) || !Number.isFinite(logprob) || logprob > 0) throw Error("scores");
    scores.set(id, logprob);
  }
  if (scores.size !== ids.length) throw Error("scores");
  const max = Math.max(...scores.values());
  const weights = ids.map(id => Math.exp(scores.get(id) - max));
  const sum = weights.reduce((a, b) => a + b, 0);
  return weights.map(w => w / sum);
}

export class Decision {
  constructor() {
    this.device = {};
    const log = (...values) => {
      const line = values.join(" ");
      const offload = line.match(/offloaded (\d+\/\d+) layers to GPU/);
      if (offload) this.device.layers = offload[1];
      if (/WebGPU model buffer size/.test(line)) this.device.webgpu = true;
      if (/causal_attn\s+= 0\b/.test(line)) this.device.bidirectional = true;
      if (/device lost/i.test(line)) this.device.lost = true;
    };
    this.engine = new Wllama({default:asset("td.wasm")}, {
      logger:{log, debug:log, info:log, error:log, warn:log}
    });
    this.engine.setCompat(null);
  }

  async load(file, signal, progress) {
    const blob = await weights(file, signal, progress);
    signal.throwIfAborted();
    progress("starting");
    this.profile = await (await fetch(asset("labels.json"), {signal})).json();
    await this.engine.loadModel([blob], {
      n_ctx:context, n_batch:context, n_ubatch:context, n_parallel:1, n_threads:1,
      n_gpu_layers:999, ctx_shift:false, warmup:false, flash_attn:true
    });
    const {layers, webgpu, bidirectional} = this.device;
    if (!webgpu || layers !== "25/25" || !bidirectional) throw Error("gpu");
  }

  async ask(state, instructions, options) {
    const {labels, token_ids} = this.profile;
    if (options.length > labels.length || new Set(options.map(x => x[0])).size !== options.length)
      throw Error("labels");
    const raw = prompt(state, instructions, options, labels);
    const tokens = await this.engine.tokenize(raw);
    if (tokens.length >= context) throw Error("length");
    const ids = token_ids.slice(0, options.length);
    for (const [i, id] of ids.entries()) {
      const extended = await this.engine.tokenize(raw + labels[i]);
      if (extended.length !== tokens.length + 1 || extended.at(-1) !== id ||
          tokens.some((v, j) => v !== extended[j])) throw Error("labels");
    }
    // The WASM build includes every New256 label omitted by the top-256.
    const result = await this.engine.createCompletion({
      prompt:tokens, n_predict:1, temperature:0, ignore_eos:true, cache_prompt:false,
      post_sampling_probs:false, n_probs:256
    });
    if (this.device.lost) throw Error("gpu");
    if (result.timings.cache_n !== 0 || result.timings.prompt_n !== tokens.length)
      throw Error("context");
    const rows = result.choices[0].logprobs.content[0].top_logprobs;
    const p = distribution(rows, ids);
    const ranked = options.map(([id], i) => ({id, p:p[i]})).sort((a,b) => b.p - a.p);
    return {choice:ranked[0].id, ranked};
  }

  async dispose() {
    await this.engine.exit();
  }
}
