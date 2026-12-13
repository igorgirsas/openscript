import fs from "fs";
import solc from "solc";
import { ethers } from "ethers";

// ---------- compile (same settings Remix uses by default: optimizer off, no viaIR) ----------
const source = fs.readFileSync(new URL("../contracts/OpenScript.sol", import.meta.url), "utf8");
const input = {
  language: "Solidity",
  sources: { "OpenScript.sol": { content: source } },
  settings: { outputSelection: { "*": { "*": ["abi", "evm.bytecode.object"] } } },
};
const out = JSON.parse(solc.compile(JSON.stringify(input)));
const errors = (out.errors || []).filter((e) => e.severity === "error");
if (errors.length) { console.error(errors.map((e) => e.formattedMessage).join("\n")); process.exit(1); }
for (const w of out.errors || []) console.log("WARN:", w.formattedMessage.split("\n")[0]);
const { abi, evm } = out.contracts["OpenScript.sol"].OpenScript;
fs.writeFileSync(new URL("./OpenScript.abi.json", import.meta.url), JSON.stringify(abi, null, 2));
console.log("Compiled. Bytecode size:", evm.bytecode.object.length / 2, "bytes");

// ---------- chain ----------
process.env.HARDHAT_CONFIG = new URL("../hardhat.config.cjs", import.meta.url).pathname;
const hre = (await import("hardhat")).default;
const keys = Array.from({ length: 10 }, () => ethers.Wallet.createRandom().privateKey);
const provider = new ethers.BrowserProvider(hre.network.provider, undefined, { cacheTimeout: -1 });
const accts = keys.map((k) => new ethers.Wallet(k, provider));
for (const w of accts) await hre.network.provider.send("hardhat_setBalance", [w.address, "0x3635C9ADC5DEA00000"]);
const [paula, igor, fernando, pharmNY, pharmNJ, patient, caregiver, stranger] = accts;
const addr = async (s) => s.getAddress();

const factory = new ethers.ContractFactory(abi, evm.bytecode.object, paula);
const c = await factory.deploy();
await c.waitForDeployment();
const as = (signer) => c.connect(signer);

const codeHash = (a, code) => ethers.solidityPackedKeccak256(["address", "string"], [a, code]);
const increase = async (secs) => { await provider.send("evm_increaseTime", [secs]); await provider.send("evm_mine", []); };

let passed = 0, failed = 0;
async function ok(name, fn) {
  try { await fn(); console.log("PASS", name); passed++; }
  catch (e) { console.log("FAIL", name, "->", e.shortMessage || e.message); failed++; }
}
async function reverts(name, fn, expected) {
  try { await fn(); console.log("FAIL", name, "-> did not revert"); failed++; }
  catch (e) {
    const msg = e.reason || e.shortMessage || e.message || "";
    if (expected && !msg.includes(expected)) { console.log("FAIL", name, "-> wrong reason:", msg); failed++; }
    else { console.log("PASS", name, `(reverted: ${expected})`); passed++; }
  }
}

async function pickupSig(signer, id, ttl = 300) {
  const block = await provider.getBlock("latest");
  const deadline = BigInt(block.timestamp + ttl);
  const nonce = ethers.hexlify(ethers.randomBytes(32));
  const h = await c.pickupMessageHash(id, deadline, nonce);
  const sig = await signer.signMessage(ethers.getBytes(h));
  return { deadline, nonce, sig };
}

const DAY = 86400;
const doc = JSON.stringify({ drug: "Methylphenidate ER", strength: "36 mg", sig: "1 tab daily", salt: "abc" });
const contentHash = ethers.keccak256(ethers.toUtf8Bytes(doc));

// ---------- admin ----------
await ok("deployer is admin", async () => { if ((await c.admin()) !== (await addr(paula))) throw new Error("admin mismatch"); });
await reverts("non-admin cannot register doctor", () => as(igor).setDoctor(igor, "Igor", "NY", codeHash(igor.address, "R4T9WD"), true), "Only admin");
await ok("admin registers doctors", async () => {
  await (await c.setDoctor(igor.address, "Igor Tavares Girsas", "NY", codeHash(igor.address, "R4T9WD"), true)).wait();
  await (await c.setDoctor(fernando.address, "Fernando Coelho", "NY", codeHash(fernando.address, "K7M2QX"), true)).wait();
  await (await c.setDoctor(paula.address, "Paula Lopes Zoza Guiro Pacheco", "NY", codeHash(paula.address, "V9C5SE"), true)).wait();
});
await ok("admin registers pharmacies in two states", async () => {
  await (await c.setPharmacy(pharmNY.address, "Pharmacy NY", "NY", true)).wait();
  await (await c.setPharmacy(pharmNJ.address, "Pharmacy NJ", "NJ", true)).wait();
});

// ---------- issue ----------
await reverts("wrong doctor code is rejected", () => as(igor).issue(patient.address, contentHash, true, 90, 30, 30 * DAY, 180 * DAY, 0, "XXXXXX"), "Wrong doctor code");
await reverts("another doctor's code does not work", () => as(igor).issue(patient.address, contentHash, true, 90, 30, 30 * DAY, 180 * DAY, 0, "K7M2QX"), "Wrong doctor code");
await reverts("non-doctor cannot issue", () => as(stranger).issue(patient.address, contentHash, true, 90, 30, 30 * DAY, 180 * DAY, 0, "R4T9WD"), "Not an active doctor");
await ok("doctor issues 90 units, 30 per 30 days, valid 180 days", async () => {
  await (await as(igor).issue(patient.address, contentHash, true, 90, 30, 30 * DAY, 180 * DAY, 0, "R4T9WD")).wait();
  const rx = await c.getPrescription(1);
  if (rx.remainingQty !== 90n || rx.contentHash !== contentHash) throw new Error("bad rx");
});
await ok("patient can list their prescriptions", async () => {
  const ids = await c.prescriptionsOfPatient(patient.address);
  if (ids.length !== 1 || ids[0] !== 1n) throw new Error("bad list");
});

// ---------- dispense ----------
await reverts("non-pharmacy cannot dispense", async () => { const p = await pickupSig(patient, 1); return as(stranger).dispense(1, 10, p.deadline, p.nonce, p.sig); }, "Not an active pharmacy");
await reverts("QR signed by a stranger is rejected", async () => { const p = await pickupSig(stranger, 1); return as(pharmNY).dispense(1, 10, p.deadline, p.nonce, p.sig); }, "QR not signed by patient or delegate");
await reverts("expired QR is rejected", async () => { const p = await pickupSig(patient, 1, 60); await increase(120); return as(pharmNY).dispense(1, 10, p.deadline, p.nonce, p.sig); }, "Pickup QR expired");
await reverts("first fill above 30 per period is rejected", async () => { const p = await pickupSig(patient, 1); return as(pharmNY).dispense(1, 31, p.deadline, p.nonce, p.sig); }, "Exceeds quantity per refill");

let reused;
await ok("partial fill: NY pharmacy dispenses 15 (stock shortage)", async () => {
  reused = await pickupSig(patient, 1);
  await (await as(pharmNY).dispense(1, 15, reused.deadline, reused.nonce, reused.sig)).wait();
  if ((await c.availableNow(1)) !== 15n) throw new Error("available should be 15");
});
await reverts("same QR cannot be reused (screenshot attack)", () => as(pharmNJ).dispense(1, 5, reused.deadline, reused.nonce, reused.sig), "Pickup QR already used");
await ok("NJ pharmacy dispenses remaining 15 of the period (cross-state)", async () => {
  const p = await pickupSig(patient, 1);
  await (await as(pharmNJ).dispense(1, 15, p.deadline, p.nonce, p.sig)).wait();
  if ((await c.availableNow(1)) !== 0n) throw new Error("available should be 0");
  if ((await c.nextRefillAt(1)) === 0n) throw new Error("next refill should be set");
});
await reverts("early refill is blocked at any pharmacy", async () => { await increase(10 * DAY); const p = await pickupSig(patient, 1); return as(pharmNY).dispense(1, 1, p.deadline, p.nonce, p.sig); }, "Too early for refill");
await ok("refill allowed after the period ends", async () => {
  await increase(21 * DAY);
  const p = await pickupSig(patient, 1);
  await (await as(pharmNY).dispense(1, 30, p.deadline, p.nonce, p.sig)).wait();
  if ((await c.getPrescription(1)).remainingQty !== 30n) throw new Error("remaining should be 30");
});

// ---------- delegation ----------
await reverts("only the patient can add a delegate", () => as(stranger).setDelegate(1, caregiver.address, true), "Only the patient");
await ok("caregiver picks up after patient delegates", async () => {
  await (await as(patient).setDelegate(1, caregiver.address, true)).wait();
  await increase(31 * DAY);
  const p = await pickupSig(caregiver, 1);
  await (await as(pharmNJ).dispense(1, 30, p.deadline, p.nonce, p.sig)).wait();
  const rx = await c.getPrescription(1);
  if (rx.remainingQty !== 0n || rx.status !== 3n) throw new Error("should be completed");
});
await reverts("completed prescription cannot be dispensed", async () => { await increase(31 * DAY); const p = await pickupSig(patient, 1); return as(pharmNY).dispense(1, 1, p.deadline, p.nonce, p.sig); }, "Prescription fully dispensed");

// ---------- revoke, replace, flag, suspend, expiry ----------
await ok("doctor issues rx #2", async () => { await (await as(fernando).issue(patient.address, contentHash, false, 60, 30, 0, 365 * DAY, 0, "K7M2QX")).wait(); });
await reverts("another doctor cannot revoke it", () => as(igor).revoke(2), "Not allowed");
await ok("pharmacy flags rx #2", async () => {
  await (await as(pharmNY).flag(2, 2)).wait();
  if ((await c.getPrescription(2)).flagCount !== 1n) throw new Error("flag not counted");
});
await ok("doctor replaces rx #2 with #3 (dose change), old one auto-revoked", async () => {
  await (await as(fernando).issue(patient.address, contentHash, false, 60, 30, 0, 365 * DAY, 2, "K7M2QX")).wait();
  if ((await c.getPrescription(2)).status !== 2n) throw new Error("old not revoked");
  if ((await c.getPrescription(3)).replaces !== 2n) throw new Error("link missing");
});
await reverts("revoked prescription cannot be dispensed", async () => { const p = await pickupSig(patient, 2); return as(pharmNY).dispense(2, 1, p.deadline, p.nonce, p.sig); }, "Prescription revoked");
await ok("admin suspends Fernando", async () => { await (await c.setDoctorActive(fernando.address, false)).wait(); });
await reverts("suspended doctor's prescription stops working at once", async () => { const p = await pickupSig(patient, 3); return as(pharmNY).dispense(3, 1, p.deadline, p.nonce, p.sig); }, "Prescribing doctor is suspended");
await reverts("suspended doctor cannot issue", () => as(fernando).issue(patient.address, contentHash, false, 10, 10, 0, DAY, 0, "K7M2QX"), "Not an active doctor");
await ok("doctor (Paula) issues short-lived rx #4", async () => { await (await as(paula).issue(patient.address, contentHash, false, 10, 10, 0, DAY, 0, "V9C5SE")).wait(); });
await reverts("expired prescription cannot be dispensed", async () => { await increase(2 * DAY); const p = await pickupSig(patient, 4); return as(pharmNY).dispense(4, 1, p.deadline, p.nonce, p.sig); }, "Prescription expired");
await ok("checkDispensable explains the reason", async () => { const r = await c.checkDispensable(4, 1); if (r !== "Prescription expired") throw new Error(r); });

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
