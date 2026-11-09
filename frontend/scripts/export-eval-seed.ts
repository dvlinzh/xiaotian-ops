// 把前端示例用例数据导出成后端 seed 用的 JSON（一次性工具，产物提交到 backend/app/seed_eval_data.json）
import { EVAL_CASES, EVAL_CASE_DETAILS, EVAL_GROUPS } from "../src/admin/data/evaldata";
import fs from "node:fs";

const datasets = EVAL_GROUPS.map((group) => ({
  id: group.id,
  name: group.name,
  description: group.desc,
  example_ids: group.caseIds,
}));

const examples = EVAL_CASES.map((item) => {
  const detail = EVAL_CASE_DETAILS[item.id];
  return {
    id: item.id,
    name: item.name,
    category: item.category,
    dimension: item.dimension,
    difficulty: item.difficulty,
    risk: item.risk,
    source: item.source,
    goal: detail.goal,
    tags: detail.tags,
    creator: detail.creator,
    created_at: detail.createdAt,
    version: detail.version,
    prev_version: detail.prevVersion,
    input: { history: detail.history, message: detail.message },
    expected_output: {
      should_do: detail.shouldDo,
      should_reply: detail.shouldReply,
      hard_boundaries: detail.hardBoundaries,
      risk_expect: detail.riskExpect,
      must_use: detail.mustUse,
      must_not_use: detail.mustNotUse,
      reference: detail.reference,
    },
  };
});

const out = { datasets, examples };
const target = process.argv[2];
fs.writeFileSync(target, JSON.stringify(out, null, 2), "utf8");
console.log("datasets", datasets.length, "examples", examples.length, "->", target);
