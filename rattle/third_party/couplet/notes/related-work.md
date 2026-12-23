# Related work, as read on 2026-12-20 (pages loaded; summaries from their READMEs)

- Guarantee Lab (github.com/trapperl/guarantee-lab): "A software guarantee system for discovering weak
  specifications ... Built with Rattle in mind." Mutation testing: "generates alternative Rattle function
  bodies while preserving the written contract." Rattle part runs on a Node.js interpreter. License not stated.
- rattle-audit (github.com/dhruvildarji/rattle-audit, Apache-2.0): lists what a reviewer still has to check
  in a proved Rattle program and "flags contracts that say less than they seem to". Includes rattle-mutate:
  "changes one thing at a time in each function that has an ensures" and asks Rattle to prove the mutant.
- rattle-witness (github.com/burhankhatri/rattle-witness): "checks Rattle contracts against concrete
  examples"; "No program execution or proof checking." License not stated.
- DafnyCert (arXiv 2611.15548): certificates that a Dafny spec is strong or weak; mutation score fallback.
- MutDafny (arXiv 2511.15403): mutation testing of Dafny specs.
- ProofPulse (arXiv 2608.30818): proof coverage for Dafny, with vacuous proofs and unneeded preconditions.
