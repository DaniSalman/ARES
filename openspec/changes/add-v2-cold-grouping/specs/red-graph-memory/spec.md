# Spec Delta

## ADDED Requirements

### Requirement: Connectivity grouping of eligible nodes
Given a set of eligible nodes, the grouping SHALL place two eligible nodes in the same block
when a lineage edge of any relation except `covers` joins them, transitively. Edges to nodes
outside the eligible set SHALL NOT join anything.

#### Scenario: Connected cold chain forms one block
- **WHEN** eligible fact F1 is the parent of eligible intent I1, which produces eligible fact F2
- **THEN** F1, I1 and F2 are in one block

#### Scenario: A hot node between two cold nodes does not join them
- **WHEN** eligible nodes A and B are linked only through a node that is not eligible
- **THEN** A and B are not joined by connectivity

### Requirement: Same-parent singleton rescue
After connectivity grouping, eligible nodes still alone SHALL be joined when they share a direct
parent that is not a summary node. Blocks of two or more SHALL NOT be merged or split by this
rule.

#### Scenario: Flat dead leaves under a hot hub
- **WHEN** a hot intent has three eligible child facts with no edges between them
- **THEN** the three facts form one block

#### Scenario: Existing block is not absorbed
- **WHEN** an eligible single node and an eligible two-node block share a parent
- **THEN** the two-node block is unchanged and the single node is not added to it

### Requirement: Minimum block size
Only blocks with at least K members SHALL be returned, where K defaults to 2. Blocks SHALL be
returned in a deterministic order: by smallest member id, with members sorted.

#### Scenario: Lone cold node is not folded
- **WHEN** an eligible node has no eligible neighbour and no eligible sibling
- **THEN** no block contains it

### Requirement: Parents are anchors, not members
Each block SHALL list as anchors the direct parents of its members that are not members
themselves and are not summary nodes. Anchors SHALL never be members of that block.

#### Scenario: Hub parent anchors its rescued leaves
- **WHEN** three eligible facts are grouped because they share a hot parent intent P
- **THEN** the block's anchors are exactly P, and P is not a member

### Requirement: Content signature
Each block SHALL have a signature determined only by its member ids, its anchor ids, and each of
those nodes' content versions. The signature SHALL NOT depend on input order. It SHALL change
when any member or anchor is added or removed, or when any of their content versions changes.

#### Scenario: Stable under reordering
- **WHEN** the same block is described with members and anchors in a different order
- **THEN** the signatures are equal

#### Scenario: Member or anchor version change
- **WHEN** a member's or an anchor's content version increases
- **THEN** the signature changes

### Requirement: Reconcile blocks with active summaries
Given the desired blocks and the signatures of the active summaries, reconciliation SHALL
return three results:
- the blocks whose signature matches an active summary (reuse);
- the blocks whose signature matches none (create);
- the active summaries whose signature matches no desired block (supersede).

Each active summary SHALL appear in exactly one of reuse or supersede.

#### Scenario: Unchanged block is reused without a model call
- **WHEN** a desired block's signature equals an active summary's signature
- **THEN** that summary is reused and the block is not in the create list

#### Scenario: Changed block supersedes the old summary
- **WHEN** an active summary's members gained a new member since it was written
- **THEN** the old summary is superseded and the new block is created
