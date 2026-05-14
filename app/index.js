import { readFileSync } from "node:fs";
import { connect, credsAuthenticator } from "@nats-io/transport-node";

const NATS_URL = process.env.NATS_URL || "nats://localhost:4222";
const ROLE = process.env.ROLE || "subscriber";
const EVENT_SUBJECT = "demo.events";
const GREET_SUBJECT = "demo.greet";

const log = (...args) => console.log(`[${ROLE}]`, ...args);

function buildConnectOptions() {
  const opts = { servers: NATS_URL, name: ROLE };
  if (process.env.NATS_CREDS_FILE) {
    const creds = readFileSync(process.env.NATS_CREDS_FILE);
    opts.authenticator = credsAuthenticator(creds);
    log(`auth: creds file ${process.env.NATS_CREDS_FILE}`);
  } else if (process.env.NATS_TOKEN) {
    opts.token = process.env.NATS_TOKEN;
    log("auth: token");
  } else if (process.env.NATS_USER && process.env.NATS_PASSWORD) {
    opts.user = process.env.NATS_USER;
    opts.pass = process.env.NATS_PASSWORD;
    log(`auth: user "${process.env.NATS_USER}"`);
  } else {
    log("auth: none");
  }
  return opts;
}

async function connectWithRetry() {
  const opts = buildConnectOptions();
  for (let attempt = 1; ; attempt++) {
    try {
      const nc = await connect(opts);
      log(`connected to ${nc.getServer()}`);
      return nc;
    } catch (err) {
      log(`connect attempt ${attempt} failed: ${err.message}`);
      await new Promise((r) => setTimeout(r, 1000));
    }
  }
}

async function runSubscriber(nc) {
  const sub = nc.subscribe(EVENT_SUBJECT);
  log(`subscribed to "${EVENT_SUBJECT}"`);
  for await (const m of sub) {
    log(`received: ${m.string()}`);
  }
}

async function runPublisher(nc) {
  let n = 0;
  log(`publishing to "${EVENT_SUBJECT}" every 2s`);
  setInterval(() => {
    const payload = JSON.stringify({ n: ++n, ts: new Date().toISOString() });
    nc.publish(EVENT_SUBJECT, payload);
    log(`published #${n}`);
  }, 2000);
}

async function runResponder(nc) {
  const sub = nc.subscribe(GREET_SUBJECT);
  log(`responding on "${GREET_SUBJECT}"`);
  for await (const m of sub) {
    const name = m.string() || "stranger";
    const reply = `hello, ${name}! (from responder, pid ${process.pid})`;
    m.respond(reply);
    log(`replied to "${name}"`);
  }
}

async function runRequester(nc) {
  const names = ["Leonardo", "Donatello", "Raphael", "Michelangelo"];
  let i = 0;
  log(`sending requests on "${GREET_SUBJECT}" every 3s`);
  setInterval(async () => {
    const name = names[i++ % names.length];
    try {
      const resp = await nc.request(GREET_SUBJECT, name, { timeout: 2000 });
      log(`got reply: ${resp.string()}`);
    } catch (err) {
      log(`request failed: ${err.message}`);
    }
  }, 3000);
}

const handlers = {
  subscriber: runSubscriber,
  publisher: runPublisher,
  responder: runResponder,
  requester: runRequester,
};

const handler = handlers[ROLE];
if (!handler) {
  console.error(`unknown ROLE "${ROLE}". expected one of: ${Object.keys(handlers).join(", ")}`);
  process.exit(1);
}

const nc = await connectWithRetry();
process.on("SIGINT", async () => { await nc.drain(); process.exit(0); });
process.on("SIGTERM", async () => { await nc.drain(); process.exit(0); });
await handler(nc);
