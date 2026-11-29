# BUCT Playground Scientific Agent Skills

This repository contains the final locally reviewed candidates for ten BUCT Playground Skill-authoring tasks. Each task directory contains the Skill and its required text resources. `GITHUB_URL.txt` in each directory points back to that task-specific public directory.

The implementations emphasize evidence-linked scientific results, explicit uncertainty, deterministic checking, bounded execution, honest partial outputs, and reusable interfaces. No prepared hidden-case answers, credentials, native traces, or evaluation artifacts are included.

## Task index

| Challenge | Topic | Best valid platform score before this candidate | Final local review |
|---|---|---:|---|
| [product-arena-01-5a9928c1](product-arena-01-5a9928c1/) | Evidence-preserving literature translation | 69.3333 | New focused tests 7/7; original functional, integrity, and public XML suites passed |
| [product-arena-02-7051d92d](product-arena-02-7051d92d/) | Minimal, semantics-preserving academic polishing | 70 | 42/42 |
| [product-arena-03-429cc14d](product-arena-03-429cc14d/) | Reference formatting and citation evidence | 57.3333 | 47/47 plus four CLI format smoke tests |
| [product-arena-04-4b82ad21](product-arena-04-4b82ad21/) | Evidence-linked introduction drafting | 54 | 63/63 |
| [product-arena-05-64faa4a2](product-arena-05-64faa4a2/) | Methods and experiments extraction and drafting | 64.6667 | 35/35 |
| [product-arena-06-6d8cf72b](product-arena-06-6d8cf72b/) | Structured scientific reading notes | 74.6667 | 29/29 plus JATS and public-PDF checks |
| [product-arena-07-865de7e4](product-arena-07-865de7e4/) | Verifiable LaTeX manuscript building | 72.6667 | Original 13/13, focused 5/5, five historical rebuilds reproduced |
| [product-arena-08-3027d350](product-arena-08-3027d350/) | Scholarly PDF parsing and evidence layout | 63 | New 7/7; original synthetic, optimized, public-PDF, and CLI suites passed; no submissions remaining |
| [product-arena-09-0e8befd4](product-arena-09-0e8befd4/) | Evidence-bound Nanopublication/TriG | 63 | New 12/12, original 25/25, compatible second-round 9/9 |
| [product-arena-10-760d1a0b](product-arena-10-760d1a0b/) | Two-paper knowledge graph with evidence and queries | No valid score; prior attempts returned evaluation errors | 49/49; platform RuntimeError root cause remains unconfirmed |

## Validation scope

All final candidates passed local UTF-8, resource-size, frontmatter, Python syntax, symlink, and credential scans. Tests include synthetic positive/negative cases and public scientific documents where available. They establish software regression evidence only; they do not predict hidden-case scores or the relative base-Agent/Skill-Agent gain.

Formal submission is intentionally not performed by this repository update. Each task retains its own platform attempt history and submission quota outside this public repository.
