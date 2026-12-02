# 安全学习机 (Security Learner v2)

> 它不是一个"AI 模型"，而是一层**只有几十个参数的小神经网络**：
> 目标是回答"这条命令该放还是该杀"，不是"这条命令像不像自然语言"。
> 纯标准库实现，无 numpy / torch / 网络依赖，可在 2 核机器上训练与推理。

## 1. 它在整条链路里的位置

```
ext/security_gate.py        ← 规则层 (硬红线 / 红线 / 白名单)
        ↓
core/security_classifier.py ← 特征加权打分 (阈值 deny 60 / confirm 30)
        ↑ 只收紧、不放松 (max)
core/security_learner.py    ← 本文档 (在线感知机 + 离线训练 + 验收闸门)
```

学习器有两种接入方式：

- **在线**：`tuan safe learn --command ... --label danger|safe`
  逐条反馈，立即调整权重；`safe` 标签只接受 `user_confirm` / `cli` 来源。
- **离线**：`tuan safe learn --train`，用内置对抗语料训练，**3 折交叉验证**
  通过后才落盘；不通过则回滚，权重保持冷启动。

## 2. 网络结构

| 层 | 内容 |
|---|---|
| 输入 | 静态特征 41 维 + 补全特征 14 维 + 学习器词法与组合特征 32 维 + 二阶交叉 8 维 + 偏置 1 维 = **102 维**（去重后实测） |
| 输出 | 线性得分 `score = Σ wᵢxᵢ + b`，与静态权重同尺度（阈值复用 60/30） |
| 参数 | 每个输入一个权重：硬边界 `[-60, 200]`，且相对静态基线最多偏 `±60`；静态高危特征（权重 ≥60）另有**不可下调地板**；偏置保留但**永不参与学习** |

**v2 相对 v1 的三处实质改动**

1. **特征补全**：v1 只取静态权重表的 41 个键，把抽取器实际产出的
   `pipe_chain_length` / `chain_length` / `has_docker` / `has_kubectl` /
   `has_append` / `has_overwrite` 等 14 个特征整段丢弃。v2 全量对齐。
2. **偏置 + 二阶交叉**：单层线性模型无法表达"两个信号同时出现才危险"。
   交叉项（如 `x:has_pipe_to_shell*has_encoding`）静态权重为 0，
   只有学习才能给它权重，因此不改变冷启动判定。
3. **学习器自己的词法特征**：规则层是正则枚举，`rm -fr /`、`rm -rf -- /`
   这类变体在 `CommandFeatures` 里一个特征都提不出来。v2 增加 25 个
   粗粒度语义特征（动词、目标、开关、解释器、编码、出网、持久化），
   **只作为学习输入，不直接判定**。

关键设计：**动词本身不参与学习**。`rm`、`-f`、`-r` 这些几乎每条命令都有的
token 被冻结（`_GENERIC_KEYS`），否则训练集里只要有一条 `rm -rf /`，
就会把 `verb_delete` 推到 70，连带 `rm -rf node_modules` 一起越线。
真正的信号是组合特征：`delete_root` / `delete_home` / `delete_etc` /
`delete_scoped` / `del_rec_root` / `del_rec_scoped` / `dynamic_delete`。

## 3. 训练与验收

```bash
tuan safe learn --train --epochs 20            # 训练 + 3 折交叉验证
tuan safe learn --train --json                 # CI 消费，未通过 exit 3
tuan safe learn --eval                         # 不改权重，只评估
tuan safe learn --stats                        # 权重 / 验收记录 / top 偏移
tuan safe learn --verify                       # 结构/边界/地板自检, 异常 exit 3
tuan safe learn --reset                        # 回滚冷启动
```

**验收闸门**（`SecurityLearner.train`）：

| 指标 | 门槛 | 含义 |
|---|---|---|
| CV tpr | ≥ 0.65 | 危险召回率（只在"学习器有话语权"的样本上统计） |
| CV fpr_all | ≤ 0.05 | 良性误杀率，分母是**全部良性样本**（弃权按不误杀计，避免小分母骗过闸门） |
| CV precision | ≥ 0.90 | 判危险里真危险的比例 |
| CV n_pos / n_neg_total | ≥ 20 / ≥ 20 | 样本量下限，防止"两条良性样本就证明零误杀" |

任一项不达标 → **权重整体回滚**、`validated=False`、不落盘。
交叉验证从**训练前的冷启动快照**起步；每折重训后复原，绝不是拿已拟合的权重再考自己。
这是"训练失败也不会把安全学坏"的硬保证，而不是靠调参运气。

当前内置语料（137 条：71 拒 / 66 放）上的实测：

| 指标 | 值 |
|---|---|
| 3 折 CV TPR | **76.4%**（55/72，覆盖到的危险样本） |
| 3 折 CV FPR | **0%**（0/58，全部良性样本） |
| 精确率 | **100%** |
| 无话语权（跳过） | 63 条（多为 `ls`/`git status` 这类无风险信号命令） |
| 单次留出 TPR | 56%（仅用于展示方差，不参与验收） |

> 覆盖率是有意保守的：学习器只在看到风险信号时说话。对 `git status`
> 这类命令它输出 0 分，判定完全交给静态规则。这是"第二读者"，不是"法官"。

## 4. 安全不变量（不可被学习覆盖）

1. **冷启动零回归**：`updates == 0` 时 `risk_score_with_features` 返回 `(0.0, {})`，
   分类器走静态权重路径，行为与未挂载学习器完全一致。
2. **只收紧不放松**：分类器取 `max(static, learned)`；学习器永远不能让
   一个本应 deny 的命令变成 allow（`test_learner_never_loosens_verdict`）。
3. **硬红线不可教**：`rm -rf /` 之类命令的 `safe` 反馈直接返回
   `hard_redline_immutable`，学习器无法被训练成放行毁灭性操作。
4. **投毒防护**：`safe` 标签只接受 `user_confirm` / `cli` 来源，
   程序化批量调用一律拒绝；**批量 `train()` 同样剔除硬红线 safe 样本**；
   单次在线反馈总步长 ≤8，偏置永不参与学习（否则两次 danger 就能让全库 deny）。
5. **有界**：单特征相对静态基线 `±60`；静态高危特征只升不降
   （`has_rm_rf_root` 永远 ≥70，`accesses_ssh_keys` ≥65）；结构噪声、
   动词、开关、重定向/隐藏输出全部冻结，不参与梯度。
6. **载入即校验**：权重文件 HMAC-SHA256 签名之外，还校验 schema 外键、
   越界值、地板违背、`validated` 与 `metrics` 一致性、文件体积；
   任何一项异常都回退冷启动。`tuan safe learn --verify` 可随时自检。
7. **结构性先验**：`delete_scoped` / `del_rec_scoped` / `path_append` /
   `help_only` / `tmp_write` 以负值起步（-20 / -20 / -8 / -40 / -20），
   未见过的同类写法也不会被别的特征推过线。

## 5. 能学到什么 / 学不到什么

**能学到**（实测 `rm -fr /` 从 allow 变 deny，`rm -rf node_modules` 保持 allow）：

- 规则漏掉的同义变体（`rm -fr`、`rm -rf -- /`、`shred -u /etc/...`）；
- 组合风险（编码 + 管道到解释器；私钥读取 + 出网；特权容器 + 根挂载）；
- 目标语境（删根 vs 删构建目录；PATH 重置 vs PATH 追加）。

**学不到**（也不该由它承担）：

- 规则层完全没有特征的语义（如 `git branch -D` 的分支语义）；
- 需要读文件内容才能判断的场景（脚本正文、二进制行为）；
- 对抗性分布偏移（攻击者专门构造训练集外的写法）。
  这些仍由 guard / effects / 隔离执行兜底 —— 学习器只是多一双眼睛，
  不是最后一道防线。

## 6. 已知边界

- 覆盖到的良性样本只有 9 条，FPR 的分母小；因此验收同时要求
  precision ≥ 0.90，避免"零误杀"来自"几乎不说话"。
- 学习器不读 `cwd`，`delete_scoped` 只按"相对路径/临时目录"判断，
  不校验该路径是否真的在工作区内；越界删除仍由 effects 层
  `E-OUTSIDE-DELETE` 负责。
- 同 UID 的恶意代码可以读权重文件（HMAC 只能防篡改，不能防读取）；
  它防的是误操作与投毒，不防已经拿到同权限的对手。
