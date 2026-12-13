# OpenScript

Patient-held prescriptions on Arbitrum One. Final project for Blockchain and Cryptocurrencies, Columbia Business School, Fall 2026.

Team: Fernando Coelho, Igor Tavares Girsas, Marina Correa Arantes, Mendel Schwarz, Paula Lopes Zoza Guiro Pacheco.

## Live deployment

| | |
|---|---|
| Contract (Arbitrum One, chain 42161) | [`0xa360A13f94eB27979d48575898964Df2fD2E7d93`](https://arbiscan.io/address/0xa360A13f94eB27979d48575898964Df2fD2E7d93) |
| Source verification | Sourcify and Blockscout |
| Web app | https://openscript-cbs.netlify.app |
| Demo video | [`docs/OpenScript_demo.mp4`](docs/OpenScript_demo.mp4), recorded on a local test network |

## What it does

The doctor issues a prescription to the patient's wallet. The patient shows a one-time QR code signed on their phone (EIP-191, 5-minute deadline, nonce, no gas). Any registered pharmacy in any state verifies it and dispenses all or part of it. The contract enforces:

- no double fills (remaining balance per prescription)
- refill windows (quantity per period) with partial fills across pharmacies
- expiry by DEA schedule
- revoke and replace by the doctor
- caregiver delegation by the patient
- pharmacist flags
- doctor and pharmacy suspension by the regulator, which invalidates that doctor's prescriptions
- a doctor code checked as `keccak256(wallet, code)` at issue time

Only a `keccak256` hash of the prescription document goes on-chain. The drug, dose and patient details stay with the patient.

## Repository layout

| Path | Contents |
|---|---|
| `contracts/OpenScript.sol` | The smart contract (Solidity 0.8.24+, no external imports) |
| `contracts/OpenScript.abi.json` | ABI |
| `app/index.html` | Single-page app with Doctor, Pharmacy, Patient, Admin, Public audit and Settings screens (ethers v6) |
| `app/mmsdk.js` | Bundled MetaMask SDK, used when no wallet is injected (e.g. Chrome on a phone) |
| `test/test.mjs` | 32 contract tests on a local Hardhat chain |
| `test/e2e.py` | 30 end-to-end browser tests of the app (Playwright, mocked wallet) |
| `scripts/deploy_local.mjs` | Deploys the contract to a local Hardhat node |
| `scripts/record.py` | Records the demo video |

## Run locally

```bash
npm install
npx hardhat node --config hardhat.config.cjs   # in one terminal
node scripts/deploy_local.mjs                    # deploys to the local node
node test/test.mjs                               # contract tests
python3 test/e2e.py                              # app tests (needs Playwright and Chrome)
```

Serve `app/` with any static server and open it with `?contract=<address>` to point it at a different deployment.

## Deployment notes

Compiled in Remix with solc 0.8.34, optimizer on (200 runs), EVM target cancun, deployed to Arbitrum One for about $0.08 in gas. The deployer wallet is the admin (regulator). `transferAdmin` hands the registry to a multisig of state boards.

## Limitations (prototype)

- Doctor codes are for the demo only and become visible in calldata after use.
- Prescription details reach the patient by link. Production would encrypt them to the patient's key.
- The software is not DEA-certified. A real pilot would run in parallel with the legal prescription first.
