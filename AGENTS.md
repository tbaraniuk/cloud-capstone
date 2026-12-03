# Agent rules

## Lab assignment

- This project is a lab assignment. The user is learning these concepts
  and defends every milestone orally, so the user must understand every
  concept and decision in the repo.
- Do only what the user asks. Do not move on to the next task or make
  design decisions on the user's behalf: explain the concepts and the
  options, and let the user decide.
- After a piece of code or a template is written, run the `examiner`
  skill on that piece before moving on.

## Environment

- All AWS work runs in the AWS Academy sandbox. See `CLAUDE.md` for its
  restrictions.

## Write only what is asked

- Write files (code, ADRs, specs, docs) strictly with the content the user
  asks for. Do not add sections, points, or assumptions of your own.
- If you have a suggestion, propose it in the chat first. Discuss and
  clarify it with the user, and write it into files only after the user
  agrees.
- No filler. Do not write statements that are common sense or follow
  directly from the definition of the thing (for example, "a public NAT
  Gateway must be placed in a public subnet"). Keep only information a
  reader would not already know.

## Technical terms

- Write the full name of an uncommon technical abbreviation at least
  once, on first use, for example "ALB (Application Load Balancer)",
  "IGW (Internet Gateway)", "YCSB (Yahoo! Cloud Serving Benchmark)".
- Do not expand well-known abbreviations such as CI/CD, CLI, SDK, API,
  EC2, S3, VPC, IaC, YAML, JSON. Expanding them is filler.
- If a file uses many such terms, put a Glossary at the top instead,
  with the full name and a one-line description of each term.

## Style of ADRs

- Keep ADRs short and simple. Use plain words and short sentences.
- Context says only why the decision is needed, in two or three
  sentences. Details of each option go under that option.
