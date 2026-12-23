---
name: topic-review
description: 100-point five-dimensional AI/tech content topic review rubric with R1-R6 hard redlines, dual-source live verification, S/A/B/C grading, and Markdown ledger archiving.
---

# Topic Review Workbench · AI Agent Skill

Use this skill whenever the user pastes candidate AI/tech news, links, tweets, or video ideas and asks to evaluate whether they are worth producing.

## Evaluation Pipeline
1. **Deduplication Gate**: Check `reviews/REVIEW_LEDGER.md` to prevent duplicate coverage.
2. **Dual-Source Live Verification**: Verify original publish date and at least 2 independent primary sources before scoring.
3. **Hard Redlines (R1–R6)**: Apply `references/02_rubric_and_redlines.md` (single-source rumor, stale news, geek-only niche, lack of visual proof, compliance risk, non-tech noise).
4. **100-Point 5D Rubric**:
   - Mass Audience Reach (25)
   - Freshness & Information Gap (25)
   - Viral Hook & Engagement Engine (25)
   - Channel Workflow Fit (15)
   - Solo Production ROI & Visual Evidence (10)
5. **Grading & Archiving**:
   - **S (85–100, zero redlines, top-3 dims >= 18)**: Immediate greenlight + full production brief + archive in `reviews/archive/`
   - **A (70–84)**: Greenlight with suggested angle upgrades
   - **B (55–69)**: Hold / merge into trend roundup / short graphic only
   - **C (< 55 or hard redline)**: Reject with 1-sentence reason
