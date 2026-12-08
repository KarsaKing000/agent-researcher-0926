# Agent Researcher

面向公司、岗位与技术主题的面试调研与知识检索原型。

## 项目概览

Web 演示端使用固定流程生成准备提纲，并通过 Fastify、React 和 SSE 展示任务事件。Python 抓取与知识检索模块独立运行，提供有步数上限的 Agent 执行循环、工具注册与校验、知识库写入审批，以及带来源的混合检索能力。

## 核心实现

- 用工具注册表和白名单约束可调用工具，校验必填项与参数类型，并记录决策、工具结果和失败状态。
- 对知识库写入先暂存待执行操作并暂停任务，批准后继续，拒绝后结束。
- 使用 SQLite 保存重叠分块和来源，合并 BM25 关键词检索与本地向量检索候选，再按相关性重排并返回可核对的原文片段。
- 抓取及重定向前检查公网地址，将外部内容视为参考资料，并对调用记录中的敏感字段脱敏。

## 当前演示边界

网页端生成提纲使用固定流程。Python 抓取和检索模块作为独立组件运行，当前网页演示没有端到端驱动完整 Python Agent。

## 技术栈

Python、TypeScript、Fastify、React、SQLite、SSE

## 验证

简历记录的验证结果包括 60 项 Python 测试与 3 个确定性评测用例通过，演示端 2 项 TypeScript 测试、类型检查、生产构建和容器健康检查通过。

## 本地检查

```powershell
python -m pytest -q
```

进入 `typescript_agent/` 后可运行：

```powershell
npm install
npm run typecheck
npm test
npm run build
```
