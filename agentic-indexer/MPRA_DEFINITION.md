# OpenMPRA binary definition of a massively parallel reporter assay

## Purpose

OpenMPRA assigns every paper exactly one final classification:

- **MPRA**
- **Not MPRA**

The classification is based on the experimental design and measurements, not on the protocol name, acronym, journal, disease area, or citations. This makes the definition usable for methods that have not yet been invented or named.

## Core definition

An **MPRA** is a sequence-resolved, massively multiplexed reporter experiment that measures how a library of many candidate regulatory sequences or variants changes reporter output in a defined biological context.

The experiment must make it possible to connect reporter output back to each tested sequence, construct, or sequence identifier. The connection may be through the insert sequence itself, a barcode, or another experimentally validated identifier.

## Requirements for the label `MPRA`

A paper is classified as **MPRA** only when the paper itself provides evidence that all of the following are true.

1. **The study performed the assay**

   The paper generated the reporter-library data or performed the reporter experiment. A paper that only analyzes, reuses, cites, or develops software for another study’s data is **Not MPRA**.

2. **It tests a sequence-defined library**

   The experiment tests many identifiable DNA or RNA sequence units. A unit may be a genomic fragment, synthetic sequence, allele, mutation, motif combination, untranslated-region segment, splice element, regulatory variant, or another designed sequence context.

3. **The test unit is linked to a reporter**

   Each test unit is placed in, controls, or is otherwise physically coupled to a reporter system. Reporter output must be affected by the tested sequence. The sequence may be outside the reporter gene, inside its transcript, or part of the reporter’s regulatory architecture.

4. **The library is measured in parallel**

   Many test units are assayed together as a pooled or genuinely multiplexed library under shared experimental conditions. A small panel of conventional reporter constructs tested one at a time is not an MPRA.

   For consistent OpenMPRA curation, approximately 100 or more distinct sequence-level units in an experiment is strong evidence that the assay is massive. This is a practical boundary rather than a biological law. If the exact number is not stated, the paper must still provide clear evidence of a large, library-based experiment rather than a small hand-picked panel.

5. **The readout is sequence-resolved and high-throughput**

   High-throughput sequencing or an equivalent molecular counting method measures reporter output, construct abundance, or both, and assigns the measurement to the corresponding test unit. Examples include reporter-RNA/DNA ratios, sequence-linked molecular counts, barcode counts, insert sequencing, or single-cell measurements with construct assignment.

   Sequencing used only to discover variants, measure endogenous expression, characterize chromatin, or confirm library composition does not meet this requirement.

6. **The measured outcome is cis-regulatory**

   The primary outcome is the effect of the tested sequence on reporter behavior. This includes activation, repression, promoter activity, enhancer activity, silencing, insulator activity, RNA stability, translation, splicing, polyadenylation, or another sequence-dependent regulatory function.

   The study does not need to demonstrate activity at the endogenous genomic locus, identify a target gene, establish disease causality, or include an in vivo validation experiment.

If any required property is absent—or cannot be supported by the paper’s evidence—the final label is **Not MPRA**.

## What does not matter to the classification

An MPRA does not require any particular:

- protocol name or acronym;
- reporter gene, promoter, vector, barcode design, or library synthesis method;
- cell type, tissue, organism, or culture system;
- episomal, integrated, in vivo, or single-cell implementation;
- number of biological replicates;
- comparison of two alleles;
- direction of regulatory effect;
- endogenous target-gene validation;
- disease, evolutionary, or therapeutic application;
- use of a separate barcode, if the tested sequence itself can be assigned to the reporter measurement.

A self-transcribing reporter or any other unfamiliar architecture is evaluated using the same requirements. It is not an exception and does not receive special treatment because of its name.

## Automatic `Not MPRA` cases

The following are **Not MPRA** unless the paper also contains a separate experiment satisfying every requirement above:

- A conventional luciferase, GFP, or similar reporter assay testing only a small number of constructs.
- A large collection of individually tested reporter wells without a pooled or sequence-resolved library design.
- RNA-seq, ATAC-seq, ChIP-seq, DNase-seq, Hi-C, eQTL, or other endogenous molecular assays without a sequence-linked reporter measurement.
- DNA-binding, protein-binding, chromatin-accessibility, or nucleosome-positioning screens without reporter output.
- CRISPR activation, interference, deletion, or perturbation screens that measure endogenous genes rather than a sequence-linked reporter.
- A pooled library in which sequencing identifies constructs but does not measure or assign reporter activity.
- A review, perspective, protocol, software paper, or methods paper that presents no new qualifying reporter-library experiment.
- A paper that only reuses a public MPRA dataset or uses MPRA results as input to another analysis.
- A follow-up paper that validates a few elements from a previous MPRA using conventional reporters but does not perform a new qualifying library experiment.
- A paper whose title, keywords, abstract, or references mention an MPRA without evidence that the paper performed the assay.

## Evidence and incomplete access

Use the strongest legally available evidence in this order:

1. full methods and supplementary methods;
2. primary results, figures, tables, and deposited data or methods;
3. a freely available preprint, accepted manuscript, or repository copy;
4. the abstract;
5. the title, keywords, or citations.

A journal article’s paywall does not exclude it. A legally available preprint, accepted manuscript, repository copy, or equivalent author version may establish that the study is an MPRA.

Data availability is not a requirement for the biological assay classification.
When the paper evidence establishes all six requirements, classify it as
**MPRA** even if the machine-readable result files cannot be located or legally
obtained. In the acquisition workflow, **Uncertain** is an operational evidence
state used only when the assay itself cannot reasonably be determined; it is not
a biological negative and must not be used merely because package collection
failed.

An abstract can support an **MPRA** label when it explicitly describes the qualifying design and results—for example, a large sequence library, a reporter-based regulatory measurement, and per-sequence high-throughput activity measurements. A title, keyword, citation, or protocol name alone is never enough.

If technical details are delegated to an earlier methods paper, an explicit statement that the current study generated and analyzed the qualifying reporter library is sufficient evidence that the current study performed the assay. The earlier paper may explain the method but cannot substitute for evidence that the current paper used it.

When evidence is incomplete, do not invent missing facts. Search the legally available preprint, manuscript, supplements, data record, and cited methods source. If the required properties still cannot be established, assign **Not MPRA** for the binary biological label; the acquisition workflow may instead retain **Uncertain** when access or conflicting evidence specifically prevents a reasonable assay determination. Record the missing evidence in the curation notes. Curation notes and confidence scores are metadata; they are not additional biological classification labels.

## Paper and study identity

- A paper is **MPRA** if at least one experiment reported in that paper satisfies all requirements.
- A paper may contain an MPRA screen and conventional follow-up experiments; only the screen must satisfy the MPRA requirements.
- Multiple papers or versions reporting the same underlying reporter-library dataset should be linked to one study record. A preprint and its journal publication are normally versions of the same study, not two studies.
- If a paper contains multiple independent reporter libraries, keep the paper as one publication record while preserving experiment-level and library-level metadata.
- OpenMPRA should distinguish the publication, the underlying study or dataset, and individual experimental arms whenever those are identifiable.

## Binary curation checklist

For each paper, answer **yes** or **no** and record the evidence location:

1. Did this study perform or generate the reporter-library experiment?
2. Did it test many identifiable sequence units?
3. Was each unit linked to a reporter output?
4. Were many units measured together as a pooled or genuinely multiplexed library?
5. Was reporter output assigned to individual units by sequencing or equivalent molecular counting?
6. Was the measured effect a cis-regulatory effect of the tested sequence?

Assign the final label using this rule:

- **MPRA:** all six answers are yes, and the experiment is clearly library-scale rather than a small reporter panel.
- **Not MPRA:** any answer is no, or the paper does not provide enough evidence to support a required yes after legally available sources have been checked.

## Short decision rule

If a study tests many identifiable sequences in a reporter library, measures reporter output for those sequences in parallel with a sequence-resolved high-throughput readout, and uses that output to measure cis-regulatory function, classify it as **MPRA**—regardless of what the authors call the protocol. Otherwise, classify it as **Not MPRA**.
