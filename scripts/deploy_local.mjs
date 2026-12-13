import fs from "fs"; import solc from "solc"; import { ethers } from "ethers";
const src = fs.readFileSync("contracts/OpenScript.sol", "utf8");
const out = JSON.parse(solc.compile(JSON.stringify({ language: "Solidity", sources: { "a.sol": { content: src } }, settings: { outputSelection: { "*": { "*": ["abi", "evm.bytecode.object"] } } } })));
const { abi, evm } = out.contracts["a.sol"].OpenScript;
const p = new ethers.JsonRpcProvider("http://127.0.0.1:8545");
const s = await p.getSigner(0);
const c = await new ethers.ContractFactory(abi, evm.bytecode.object, s).deploy();
await c.waitForDeployment();
console.log(await c.getAddress());
