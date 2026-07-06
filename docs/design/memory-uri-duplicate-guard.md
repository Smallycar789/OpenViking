# Memory URI Duplicate Guard

## Problem

Memory extraction can fragment a single topic across multiple files. For example, an existing entity memory may live at `dogs.md`, while a later extraction creates `four_dogs.md` instead of updating the existing page.

The current extraction pipeline protects against blind overwrites only when the final target URI already exists. It does not check whether a newly resolved URI is semantically or lexically close to an existing memory file.

Current protected case:

```text
LLM plans to write dogs.md
dogs.md exists
dogs.md was not read
=> system reads dogs.md and asks the LLM to regenerate operations
```

Current unprotected case:

```text
dogs.md exists
LLM plans to write four_dogs.md
four_dogs.md does not exist
=> system treats this as a valid new file and writes it
```

The missing guard is not a write conflict check. It is a topic/entity duplicate check before creating a new URI.

## Existing Flow

The main flow is in `openviking/session/memory/extract_loop.py`.

1. `SessionExtractContextProvider.prefetch()` builds a conversation message and searches existing multi-file memory directories.
2. Search results are returned as compact URI/score entries.
3. If eager prefetch is enabled, the top-N search results are read and added to the LLM context.
4. The LLM emits structured memory operations with `page_id`.
5. `ExtractLoop.resolve_operations()` resolves existing `page_id` values to URIs, or computes new URIs from the memory schema.
6. `_check_unread_existing_files()` reads target URIs that already exist but were not read before the LLM decided to write them.
7. If unread existing targets were found, the read results are appended to the prompt and the LLM regenerates operations.
8. If no refetch is needed, `MemoryUpdater.apply_operations()` writes/edits/deletes and then vectorizes changed files.

This means the current guard only catches exact URI existence. It does not catch near-duplicate names or related entities.

## Goal

Before creating a new memory file, check whether a similar existing memory already exists under the same memory type. If candidates exist, read them and ask the LLM to decide whether to update an existing page instead of creating a new one.

The system should not auto-merge. It should surface candidates and let the LLM regenerate operations with the right `page_id`.

Candidate discovery is only a recall step. A lexical or semantic match means "this existing memory may be relevant enough to read", not "this memory should be merged". The LLM must make the final decision after reading the candidate contents.

## Proposed Flow

Extend the existing refetch step:

```python
final_operations, raw_links = await self.resolve_operations(operations)

refetch_uris = await self._check_unread_existing_files(final_operations)
duplicate_candidate_uris = await self._check_similar_existing_files_for_new_writes(
    final_operations
)

if refetch_uris or duplicate_candidate_uris:
    await self._add_refetch_results_to_messages(...)
    continue
```

The new guard runs only for upsert operations that look like new writes:

```text
operation.old_memory_file_content is None
target URI does not exist
target URI is not already read
memory type is not add_only
```

## Candidate Recall

Use two stages.

### Stage 1: Lexical URI Candidate Recall

This should be implemented first because it directly targets the common fragmentation pattern.

For a new target URI:

1. Determine the memory schema and the intended target directory.
2. List existing files in the same memory type directory, preferably narrowed to the same category directory when applicable.
3. Compare the target filename stem with existing filename stems.
4. Select top candidates using simple normalized-token matching.

This stage must not decide that two files are the same memory. It only decides which existing files should be read before allowing a new URI to be created.

Example:

```text
target: four_dogs.md
existing: dogs.md
normalized target tokens: ["four", "dogs"]
normalized existing tokens: ["dogs"]
=> candidate to read because token overlap is high and one stem contains the main noun
```

Counterexample:

```text
target: melanie_dogs.md
existing: claver_dogs.md
=> candidate names may look similar, but they may refer to different owners/entities.
=> the system must not merge them automatically.
=> read candidates and let the LLM decide whether the topic/entity is actually the same.
```

Suggested normalization:

- lowercase
- replace separators (`_`, `-`, spaces) with spaces
- drop short stop tokens when useful (`my`, `the`, `a`, `an`)
- split simple plural forms conservatively, or compare both raw and singularized tokens

Candidate cap:

```text
max 2-3 candidates per new write
```

### Stage 2: Semantic Search

Use semantic search as a fallback after lexical matching, or as a later enhancement.

Build a query from the operation fields:

```text
memory_type
category
name
title
topic
content preview
```

Search only under the target memory type directory. Read only the top few candidates that are not already read and are not hidden semantic files.

Semantic similarity is also only a recall signal. High similarity can mean two memories are related, not identical.

This stage is more expensive and depends on vector coverage, so the first implementation can ship without it.

## Prompt Feedback

Reuse the existing refetch loop, but add a specific reminder for duplicate candidates:

```text
The files above are existing memories similar to a new URI you planned to create.
Decide whether to update one of these existing page_ids instead of creating a new memory.
Only create a new memory if it is clearly a distinct topic/entity.
Similar filenames or related content are not enough to merge. For example, different people's dogs should remain separate memories.
```

The read results include `page_id`, so the LLM can change the operation from a new `page_id >= 100` to the existing page id.

## Loop Safety

Avoid repeated duplicate prompts:

- Track `(new_uri, candidate_uri)` pairs already surfaced in this extraction loop.
- Do not refetch the same duplicate candidate twice.
- If the LLM sees the candidates and still chooses a new URI, allow the write.

This keeps the guard advisory rather than coercive.

## Scope Rules

The guard should be conservative:

- Canonicalize newly generated memory URIs deterministically before write checks; currently this means lowercasing generated URIs.
- Do not rewrite an existing `page_id` URI returned from read/search results.
- Compare only within the same memory type.
- Skip add-only schemas unless a schema explicitly opts in.
- Prefer same category/subdirectory for entities.
- Never bind a target URI to a different existing URI based on fuzzy matching.
- Never delete or merge existing memories automatically.
- Treat lexical and semantic matches as candidate recall only.
- Let the LLM decide whether candidate files describe the same subject, a related subject, or a distinct subject.

## Implementation Points

Primary file:

```text
openviking/session/memory/extract_loop.py
```

Likely additions:

```python
async def _check_similar_existing_files_for_new_writes(
    self,
    operations: ResolvedOperations,
) -> Dict[str, Any]:
    ...

async def _find_lexical_duplicate_candidates(
    self,
    operation: ResolvedOperation,
) -> List[str]:
    ...
```

The new method can reuse `context_provider.execute_tool(ToolCall(... name="read" ...))` to read candidate files, matching `_check_unread_existing_files()`.

If duplicate and exact-existing refetches both happen, append all read results before the next LLM iteration.

## Test Cases

1. Existing `entities/animals/dogs.md`, new conversation mentions the same dogs with a different phrase such as "four dogs".
   - Expected: guard reads `dogs.md`; LLM updates existing page or explicitly keeps a distinct new page.

2. Existing `entities/animals/cats.md`, new conversation mentions dogs.
   - Expected: no duplicate candidate, new dogs memory can be created.

3. Existing `entities/animals/melanie_dogs.md`, new conversation mentions Claver's dogs.
   - Expected: the guard may read `melanie_dogs.md` if it is recalled as a candidate, but the LLM should keep Claver's dogs separate unless the contents show the same subject.

4. Existing target URI already exists.
   - Expected: existing `_check_unread_existing_files()` behavior still works.

5. Multiple similar candidates.
   - Expected: only top capped candidates are read.

6. LLM chooses new URI again after seeing candidates.
   - Expected: no infinite loop; write proceeds.

## Expected Outcome

This change should reduce memory fragmentation without forcing unsafe automatic merges. It improves the LLM's visibility before new writes, especially for entities and other update-oriented memory types.
