# 设计说明

## 目标

把原本依赖 Playwright + 真实浏览器的刷课流程，改成纯 HTTP 实现，同时保持代码可测、可扩展。

## 分层

    组合根 (__main__.py)
      |
      v
    services  业务编排：LoginService / StudyService
      |  依赖协议
      v
    ports     HttpTransport / OcrEngine / CaptchaReader / CourseRepository / Player
      ^  实现
      |
    adapters  httpx / ddddocr / gp 接口 / 签名算法
      |
      v
    domain    纯数据 + 业务规则（零第三方依赖）

依赖方向永远指向内层。domain 和 ports 不知道 httpx 的存在。

## 六大原则落地

### 单一职责（SRP）

| 类 | 唯一职责 |
|---|---|
| Credentials / Session / Section / Course | 承载数据并校验自身不变量 |
| GpCaptchaReader | 取验证码图 |
| DdddOcrEngine | 图转文字 |
| HttpxTransport | 发 HTTP 请求 |
| GpCourseApi | 课程查询 |
| GpPlayer | 播放页解析与上报 |
| study_signature | 签名与 base60 编码（纯函数） |
| LoginService | 登录用例 |
| StudyService | 逐节学习用例 |

### 开闭原则（OCP）

换 OCR、换 HTTP 库、换存储都只需新增一个协议实现，服务层一行不改。
新增「扫码登录」是加一个 QrLoginService，而不是在 LoginService 里塞 if。

### 里氏替换（LSP）

测试里的 FakeTransport / FakeOcr / FakeRepository / FakePlayer 可无缝替换真实实现，
54 个测试 0.15 秒跑完，全程不碰网络。

### 接口隔离（ISP）

HttpTransport 只有 get / post_form / post_raw 三个方法；
Player 只有 open / record / select_next；CourseRepository 只有四个只读查询。
没有把用不到的能力塞进接口。

### 依赖倒置（DIP）

服务层构造参数全是协议。适配器在组合根装配。
tests/test_architecture.py 用 AST 检查：domain/services 里出现 httpx/ddddocr 导入即失败。

### 迪米特法则（LoD）

StudyService 只跟 CourseRepository / Player 两个协作者对话，
不知道 playUrl、签名密钥、base60 编码的存在。

## 已验证的协议

全部经过真实请求验证。

### 登录

| 项 | 值 |
|---|---|
| 验证码 | GET /gp6/system/manager/kaptcha?d=<毫秒>，无状态 JPEG，120x35 |
| 登录 | POST /gp6/system/manager/login/valid，form 编码 |
| 表单 | from=1、userName、password（MD5）、captcha、platformId |
| 头 | Hrt-Random: <毫秒> |
| 成功 | {code:0, msg:1, data:<jwtToken>} |
| 验证码错 | {code:1, msg:验证码不正确或过期} |
| 密码错 | {code:1, msg:用户名或者密码不正确} |
| 需扫码/人脸 | code=0, msg=2 |
| 需先引导 | code=0, msg=3, data=<url> |
| 会话校验 | POST /gp6/system/stu/user/getSession，头 hrttoken |

### 课程

| 项 | 值 |
|---|---|
| 计划列表 | GET /gp6/lms/stu/trainplan/list（trainplanType 77_8/77_11/77_25） |
| 课程列表 | GET /gp6/lms/stu/trainplanCourseHandle/selected_course（learnFinish=0/1） |
| 课程详情 | GET /gp6/lms/stu/course/courseDetail（chapter_list -> section_list） |
| 播放地址 | GET /gp6/lms/stu/course/playVideo -> data.playUrl（带加密 param） |

注意：trainplanType 参数对返回结果影响有限，实测三种类型返回同一计划。

### 学时上报（最关键的发现）

从播放器 hrtplayer.min.js 的 send() 逐行还原：

    key   = 'chaXs2--c' + token[1:5]
    ts    = 当前毫秒时间戳
    sig   = base64( HMAC_SHA256(key, token + time + ts) )
    body  = base60( JSON({token, time, timestamp, signature}) )
    POST  https://videoadmin.chinahrt.com/videoPlay/takeRecordByToken
    Content-Type: text/html;charset=UTF-8
    -> {code:'0', status:0, message:'成功', data:'<下一个 token>'}

其中 base60 不是标准 base64：把整个 JSON 字节串当成大整数，
用 0-9A-Za-z 的前 60 个字符做进制转换（播放器里的 encodeBytes）。

### 上报 token 的真实语义

**第一个 token 的来源**：`GET https://videoadmin.chinahrt.com/videoPlay/playEncrypt?param=<加密串>`
返回的 HTML 在服务端渲染时生成，正文里直接写着：

    new DPlayer({ ..., take: { token: '<32 位 hex>' } });

已验证的事实：

| 观察 | 结论 |
|---|---|
| 同一 playUrl 连 GET 5 次，得到 5 个不同 token | token 每次渲染现场生成，与 URL 无关 |
| `playVideo` 响应里没有 32 位 hex | token 不由 playVideo 下发 |
| /videoPlay/getToken 等 5 个候选路径全 404 | 没有独立的取 token 接口 |
| 不带 param / 篡改 param -> 「参数错误」 | param 是真正的授权凭证 |
| 无 UA 时 404，带任意浏览器 UA 时 200 | 页面只做 UA 过滤，不校验登录态 |
| 不同小节的 param 不同，同一小节恒定 | param = 加密(用户+课程+小节) |

**响应 data 的语义（此前的理解是错的）**：

```json
{"code":"0","status":0,"message":"成功","data":"<token>"}
```

data 是服务端下发的**权威 token**，分两种情况：

- 当前 token 仍然有效 -> 原样回显（看上去没变化）
- 当前 token 已经失效 -> **返回一个全新的 token**

所以不能写成"只有 data 变了才更新"。必须**无条件采用 data 作为下一次上报的 token**。
否则一旦遇到失效时刻，后续所有上报都会用废 token 而失败。

代码里的体现：`RecordResult.next_token` 恒为服务端返回的 data，
`StudyService` 每次上报后都调用 `session.advanced_to(current, result.next_token)`。

（早期的取样恰好都落在 token 仍有效的窗口内，看到 data 恒等于输入，
因而误判成"永远回显"。这是一次典型的取样偏差。）

## 修复的原项目缺陷

| 原缺陷 | 修复 |
|---|---|
| 用最后一节是否学完代表整门课 | Course.is_finished 基于全部小节 |
| i == len(section_list) 恒假导致 IndexError | pending_sections 按顺序遍历 |
| 验证码错误死循环 | CaptchaError 有上限重试，其它错误立即失败 |
| 上报 token 靠拦截浏览器响应 | 直接从播放页 HTML 解析 |
| json=json.dumps(data) 双重编码 | 按协议发 base60 原始 body |
| 无超时/无状态码检查 | 传输层统一 raise_for_status |

## 风险

直接调用上报接口属于伪造学习记录。平台侧存在行为日志（rxlog.chinahrt.com）、
人脸/扫码验证、当日课时上限等风控。使用后果由使用者承担。