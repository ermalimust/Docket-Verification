import fs from 'node:fs';
import {provision} from './experiments/code/bft_prototype/flight.mjs';
if(process.argv.length!==3)throw Error("usage: node provision.mjs <new-local-replica-config>");
provision(JSON.parse(fs.readFileSync(process.argv[2],'utf8')));
