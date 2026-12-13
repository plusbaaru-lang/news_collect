---
title: "Rust製推論エンジン Infire のアーキテクチャと設計知見"
description: "Cloudflareが開発・オープンソース化したRust製LLM推論エンジン「Infire」の内部構造、RDMAを用いたPrefill/Decode分離技術、およびGPU利用効率化の設計知見を解説する資料。"
date: "2026-12-13"
category: "infrastructure"
tags: ["Infire", "Rust", "LLM推論", "Disaggregated Prefill", "RDMA", "Cloudflare"]
score: 4.9
source_url: "https://blog.cloudflare.com/open-sourcing-infire"
generated_by: "gemini-3.5-flash"
---

# Rust製推論エンジン Infire のアーキテクチャと設計知見

!!! abstract "1. ひとことで言うと"
    Cloudflareが開発・オープンソース化したRust製LLM推論エンジン「Infire」の内部構造、RDMAを用いたPrefill/Decode分離技術、およびGPU利用効率化の設計知見を解説する資料。

**カテゴリ**: インフラ　**作成日**: 2026-12-13　**重要度スコア**: 4.90 / 5　
**選定理由**: Cloudflareがオープンソース化した高効率な推論エンジンの仕組みや、RDMAを活用した分散プリフィル技術の設計思想を深く学べるため。

!!! warning "この資料について"
    この資料は AI が公開情報をもとに自動生成したものです。本文中の `[S1]` などの記号は末尾の「参考資料」に対応しています。
    出典記号のない記述や「（推測）」と書かれた部分は AI による補足です。重要な判断の前には必ず公式情報を確認してください。

## 用語の確認

- **Prefill**: LLM推論の第一段階であり、入力プロンプトの全トークンを一括で処理して初期のKey/Valueキャッシュを生成する計算主導（Compute-bound）なプロセス。
- **Decode**: LLM推論の第二段階であり、生成済みのトークンとKVキャッシュを参照しながら1トークンずつ逐次生成するメモリ帯域主導（Memory-bound）なプロセス。
- **KV Cache (Key/Value Cache)**: 過去に計算したアテンション機構のKeyとValueのベクトルをGPUメモリ上に保持し、次回以降のトークン生成時の再計算を回避する仕組み。
- **Continuous Batching**: 到着タイミングが異なる複数の推論リクエストを、トークン生成ステップごとに動的にまとめて同時にGPU処理するバッチ処理手法。
- **Disaggregated Prefill/Decode (PD分離)**: PrefillフェーズとDecodeフェーズを物理的に別々の推論サーバーに分離し、それぞれの要求特性に合わせたハードウェア構成とスケーリングを行うアーキテクチャ。
- **RDMA (Remote Direct Memory Access)**: CPUやオペレーティングシステムを介さず、ネットワークインタフェースカード（NIC）間で直接コンピュータのメモリ（またはGPUメモリ）データを高速転送する技術。
- **MLA (Multi-head Latent Attention)**: アテンション計算において全KVヘッドのベクトルを直接保存する代わりに、圧縮された潜在ベクトル（Latent Vector）を保持することでKVキャッシュのメモリ消費を劇的に抑えるメカニズム。
- **Mooncake**: 分離推論システムにおいて、RDMAを利用してGPUメモリ間のKVキャッシュ転送やストレージ管理を高速に行うオープンソースの転送エンジンライブラリ。

## 2. 登場した背景・解決したい課題

大規模言語モデル（LLM）の台頭に伴い、AIプロダクトの需要は急速に拡大していますが、その基盤となる高性能GPU（NVIDIA H100やH200など）は極めて高価であり、世界的に供給が不足する希少な計算リソースとなっています [S1, S2]。世界人口の95%に対して50ms以内のレイテンシでエッジネットワークを提供するCloudflareのような環境では、従来型の集中型データセンターによる推論運用とは異なり、限られたGPUリソースの利用率を極限まで高め、低コストかつ低遅延で多数のリクエストを処理することが不可欠でした [S2]。

従来、多くの推論基盤ではPythonベースのオープンソースエンジンであるvLLMが広く利用されてきました [S2]。vLLMは単一の高性能ノード上で特定のモデルを専用実行する環境には大変優れているものの、エッジネットワーク特有の要求には課題が存在していました [S2]。具体的には、複数サービスと同居するマルチテナント環境において、Pythonプロセスを安全に実行するためにgVisorなどの軽量仮想化・サンドボックス層が必要となりました [S2]。この追加の仮想化層は大きなCPUオーバーヘッドを生み出し、実負荷下ではvLLMインスタンスが最大2.5 CPUコアを消費して他の重要サービスとCPUを奪い合い、結果としてGPU利用率を著しく低下させる要因となっていました [S2]。また、Pythonの解釈実行によるオーバーヘッドや低レベルメモリ制御の制約も、CPUバウンドなネックを引き起こす一因でした [S2]。

さらに、LLM推論のアルゴリズム的な特性も効率化の壁となっていました [S1, S2]。推論処理は「入力文を一括処理するPrefillフェーズ」と「1トークンずつ逐次出力するDecodeフェーズ」に分かれます [S1]。Prefillは主にGPUの計算能力に依存（Compute-bound）し、Decodeはメモリ帯域幅に依存（Memory-bound）します [S1]。これらを同一のGPU上で混在させて実行すると、重いPrefill処理がDecode側のトークン生成を待たせることになり、GPUの計算リソースやメモリ帯域に無駄が生じて応答レイテンシが大幅に悪化します [S1]。

このような技術的・インフラ的な課題を根本から解決するため、CloudflareはRust言語を用いた高効率推論エンジン「Infire」の開発を行いました [S1, S2]。Infireは、CPUオーバーヘッドを最小化し、独自のバッチ処理やKVキャッシュ管理、CUDAカーネルの直接制御を可能にすることで、少ないGPU台数で従来のエンジンを超えるスループットと低レイテンシを実現することを目的として設計されました [S1, S2]。（一般的な知識に基づく補足：Infireは研究的プロジェクトとして成果を上げたのち、オープンソースとしてGitHubに公開されています [S1]。）

## 3. 技術的な仕組み

### 前提知識: PrefillフェーズとDecodeフェーズの特性の違い

LLMの推論処理は大きく2つの段階（フェーズ）に分かれており、それぞれハードウェア資源に対する要求が大きく異なります [S1]。

1. **Prefill（プリフィル）フェーズ**: ユーザーが入力したプロンプト全体（数十〜数千トークン）を最初に読み込み、一気に計算するステップです [S1, S2]。入力トークンがすべてあらかじめ手元に揃っているため、巨大な行列とベクトルの積を並列処理（GEMM: 行列×行列積）に変換することが可能です [S2]。このため、GPU内のTensor Coreなどの計算ユニットをフル活用しやすく、処理のボトルネックは「GPUの純粋な計算能力（Compute-bound）」となります [S1, S2]。

2. **Decode（デコード）フェーズ**: Prefill完了後、回答となるトークンを1文字（1トークン）ずつ順番に生成していくステップです [S1, S2]。前のステップで生成された1トークンを入力として次のトークンを予測するため、計算自体は小さなベクトル×行列積（GEMV）の繰り返しとなります [S2]。このとき、過去のコンテキスト全体のアテンション情報を計算するために巨大なモデル重みやKVキャッシュを毎回GPUメインメモリ（HBM）から読み出す必要があり、計算ユニットの速度に対してメモリからデータを運ぶバス幅が追いつかない「メモリ帯域幅の限界（Memory-bound）」がボトルネックとなります [S1, S4]。（一般的な知識に基づく補足：H100 GPUでは計算コアの能力がメモリ帯域の約600倍に達するため、Decodeのメモリネックは特に顕著です [S4]。）

この2つのフェーズを同じGPU上で同じタイミングで実行しようとすると、計算重視のPrefillが帯域重視のDecodeを割り込ませて遅延を生み出し、双方の効率を損なうことになります [S1]。

### 前提知識: KVキャッシュの役割とメモリ管理の要件

LLMのアテンションメカニズム（Self-Attention）では、新しいトークンを生成するたびに、それまでに登場したすべてのトークンに対する「Key」および「Value」ベクトルとの相関関係を計算する必要があります [S2]。

もし新しいトークンを出力するたびに過去のトークンのKey/Value値をゼロから再計算すると、コンテキストが長くなるにつれて計算量が爆発的に増大してしまいます [S2]。これを防ぐために、一度計算した過去トークンのKey/ValueベクトルをGPUのVRAM上に保存しておく仕組みが「KVキャッシュ」です [S1, S2]。

KVキャッシュを利用することで計算量は大幅に削減されますが、一方で巨大なVRAM領域を消費するという新たな問題が生じます [S2]。例えば、コンテキストウィンドウが128kトークンのLlama 3のようなモデルで各プロンプトに対して事前に最大メモリ量を確保してしまうと、H100 GPUを使用しても同時にわずか4つのリクエストしか並行処理できなくなります [S2]。そのため、最新の推論エンジンでは、KVキャッシュを固定長ブロック（ページ）単位で動的に割り当てる「PagedAttention」のようなメモリ管理機構や、KVキャッシュ自体のデータ構造をコンパクト化する技術が不可欠となっています [S1, S2]。

### 前提知識: Tensor Parallelism (TP) と Pipeline Parallelism (PP)

巨大なLLMを複数台のGPUに分散して実行・推論する際、主に2つのモデル並列化手法が用いられます [S1]。

1. **Tensor Parallelism (TP: テンソル並列)**: 単一のニューラルネットワーク層（アテンション層やMLP層の重み行列）を列方向または行方向に分割し、複数のGPUで同時に行列計算を実行する手法です [S1]。（一般的な知識に基づく補足：計算の途中でGPU同士が高速なNVLink等を通じて中間結果（All-Reduceなど）を極めて頻繁に同期する必要があります。）そのため、同一ノード内の高速な通信帯域を持つGPU群（例: TP4やTP8）で適用されます [S1]。

2. **Pipeline Parallelism (PP: パイプライン並列)**: モデル全体の「層（レイヤー）」をいくつかのグループに分け、異なるGPU（または異なるノード）に順番に割り当てる手法です [S1]。例えば60層のモデルがある場合、第1〜30層をGPU 0群、第31〜60層をGPU 1群に担当させます。データはステージ間を順番に通過（パイプライン伝送）していきます [S1]。TPに比べてGPU間の通信頻度が低く、ノード間をまたぐ大規摸構成に適しています [S1]。

Infireの分散構成では、処理特性に応じて「PrefillサーバーはTP4 / PP2構成」「DecodeサーバーはTP8 / PP1構成」といった異なるトポロジを柔軟に割り振って運用されています [S1]。

### Infireの基本システムアーキテクチャとJITコンパイルによる起動処理

Infireは主に3つの内部コンポーネントで構成されたRust製推論エンジンです [S2]。

1. **OpenAI互換 HTTP サーバー**: Rustの高効率HTTPライブラリである `hyper` 上に構築されています [S2]。クライアントからのリクエスト（テキスト、Chatトランスクリプト、Temperatureなどのパラメーター）を受け取り、HuggingFaceの `tokenizers` クレートを用いてテキストを数値列（トークンID）へ高速に変換します [S2]。
2. **Batcher（バッチャ）**: 入力されたトークン列を受け取り、GPU上で複数リクエストを効率的に同時実行するための動的スケジュールを管理します [S2]。「Continuous Batching with Chunked Prefill」を採用しており、入力プロンプトのPrefillトークンと、既存リクエストのDecodeトークンを同一バッチ内に最適に詰めて処理します [S2]。
3. **Infire Engine（推論エンジン核心部）**: CUDAカーネルの直接起動、KVキャッシュのページ管理、およびGPUメモリ制御を担います [S1, S2]。

また、Infireはプラットフォーム起動時の遅延（コールドスタート）を劇的に短縮する設計工夫を備えています [S2]。ストレージ（Cloudflare R2等）やキャッシュからモデル重み（BF16形式など）を読み出す際、CUDAのPage-Locked（Pinned）ホストメモリと複数ストリームによる非同期転送（CUDA asynchronous copy）を活用してGPUへ重みを転送します [S2]。これと並行して、モデルの構造パラメーターに応じた必要なCUDAカーネルのJust-In-Time (JIT) コンパイルを実行します [S2]。重みの転送とカーネルコンパイルを並列処理（隠蔽）することで、例えばLlama-3-8B-Instructモデルのディスクからの起動時間を4秒未満に抑えることに成功しています [S2]。

### RDMAを活用したPrefill/Decode分離（PD分離）の処理フロー

InfireのPrefill/Decode分離（PD分離）構成は、ルーター（infire-server-router）、Prefillサーバー（--execution-mode=prefill）、およびDecodeサーバーの3つの独立したプロセス/ノード群で動作します [S1]。以下に、1つの推論リクエストが受け付けられてから回答が返却されるまでのステップを順を追って説明します [S1]。

1. **リクエスト受領とルーティング**: ルーター（infire-server-router）がOpenAI互換のHTTPリクエストを受け取ります [S1]。ルーターはリクエストを一意に識別する `request-id` を生成し、指定がなければサンプリングシード値を付与した上で、 Prefill サーバーと Decode サーバーの両方へ同時にリクエストを転送します [S1]。
2. **Prefill計算と最初トークンの生成**: Prefill サーバーはプロンプトをトークナイズしてGPU上で一括計算を行い、KVキャッシュを生成・蓄積するとともに、最初の出力トークン（y₀）をサンプリング生成します [S1]。
3. **Decode側での転送先準備と通知**: Decode サーバーは独自に同じプロンプトをトークナイズして必要なKVキャッシュのページ数を計算し、自身のGPUメモリ上の受信先アドレス情報（destination）を組み立てます [S1]。その後、Prefill サーバーのHTTPエンドポイント（`PUT /prefills/<request-id>/destination`）に対してJSON形式で転送先情報を送信します [S1]。
4. **検証とRDMAによるKVキャッシュ転送**: Prefill サーバーは転送先情報を受け取ると、`request-id` の整合性、プロンプトのトークン数、トークンIDのハッシュダイジェスト（sha256）、およびKVキャッシュのレイアウト互換性を厳密にチェックします [S1]。安全性が確認されたら、Mooncake Transfer Engineを通じて、CPUメモリを経由せずにRDMA経由でPrefill側GPUメモリからDecode側GPUメモリへKVキャッシュデータを直接高速転送します [S1]。
5. **キャッシュ解放とStreaming Decode開始**: 転送完了後、Prefill サーバーはレスポンスレシートを返却し、自信のKVキャッシュページを即座に解放します [S1]。Decode サーバーは最初のトークン y₀ を出力し、受け取ったKVキャッシュを引き継いで y₁ 以降のトークンを連続生成（Decode）し、ルーター経由でクライアントへレスポンスをストリーミング返却します [S1]。

### MooncakeによるGPU Direct RDMA転送とデータ互換性検証

Prefill/Decode分離構成における最大の技術的ボトルネックは、 Prefill サーバーで作成された数十GB〜数百GBにも及ぶKVキャッシュを、いかに低遅延で Decode サーバーのGPUメモリへ転送するかという点にあります [S1]。

Infireでは、中国のAI研究チーム等によってオープンソース化された分配送信ライブラリ「Mooncake」を採用しています [S1]。MooncakeはC++で記述されていますが、Infire開発チームはRustから安全かつゼロオーバーヘッドで呼び出せる独自のRustバインディング `mooncake-rs` を作成して統合しました [S1]。

起動時、各InfireサーバーはGPUメモリ内にKVキャッシュ用ページ領域をあらかじめ大量に確保（Pre-allocate）し、それをRDMAネットワークサブシステムに事前登録（Register）しておきます [S1]。これにより、転送発生時にホストCPUやシステムカーネルの介入、あるいはCPUメインメモリへのステージングコピーを一切挟むことなく、InfiniBandなどの400 Gb/s RDMAネットワークインタフェースを介した「GPU Memory to GPU Memory」の直接DMA伝送が実現します [S1]。

転送データのスケール感として、Kimi K2.7 Codeモデル（8x H200 GPU構成）におけるBF16形式のKVキャッシュ量は、8kプロンプトで約4.50 GB、256kプロンプトでは約144 GBに達します [S1]。8本の400 Gb/sリンクをフル活用した場合の理論転送時間は8kプロンプトで11.2 ms、256kで360 msとなります [S1]。さらにInfireのPD分離実装では、KVキャッシュの精度形式として「FP8 (fp8_e4m3)」のみをサポート対象とすることで、転送データ量および転送時間をBF16の半分（50%）に削減しています [S1]。

転送時にはネットワーク上の障害やデータ破損、悪意あるリクエストを防止するため、プロンプトのトークンダイジェスト比較や、`tokens_per_page`・`layer_count`・`tensor_parallel_size` などの構造定義が一致しているかを転送前に厳格に確認するプロトコル設計となっています [S1]。

### Rust採用によるパフォーマンス利点と設計上のトレードオフ

Infireがプロトタイピング段階から一貫してRust言語を採用した背景には、言語特性に由来する明確なパフォーマンス上の理由と、運用上の設計思想が存在します [S1, S2]。

**パフォーマンス上のメリット:**
1. **CPU消費とガベージコレクションの排除**: Python環境（vLLM等）で課題となるGIL（グローバルインタプリタロック）やガベージコレクション（GC）による予測不能なポーズ時間が存在しません [S2]。これにより、マルチスレッド環境下でもCPUリソース消費を極限まで抑えることができます [S2]。
2. **サンドボックス層の撤去による低レイテンシ化**: Pythonコードをマルチテナントなエッジノードで動かす際に必須となっていたgVisor等の仮想化サンドボックスが不要となり、ネイティブプロセスとして直接実行可能になりました [S2]。これにより、インスタンス起動遅延が短縮され、最大2.5 CPUコアに達していた余計な仮想化オーバーヘッドが解消されました [S2]。
3. **メモリ安全性と細粒度のCUDA制御**: Rustの所有権・型システムにより、マルチスレッドでのバッチ管理や動的メモリ割り当てをスレッドセーフかつメモリ安全に行うことができます [S1, S2]。FFI（Foreign Function Interface）を通じてCUDA APIや独自カーネル、C++製ライブラリ（Mooncake）と直接低レイテンシで連携できます [S1, S2]。

**設計上のトレードオフと課題:**
- **エコシステムの成熟度と開発スピード**: ML/AI分野ではPythonが主流であり、最新のオープンソースモデルや量子化手法、新機能が日々Pythonライブラリ（PyTorch等）向けにリリースされます。Rustでこれらを追従するには、カーネルやモデル構造を独自に移植・再実装する必要があり、開発コストが高くなります [S1]。（実際にInfireはオープンソース化時点で、急速進化するエコシステムの最新モデル追従面で他エンジンより一世代遅れる形となりました [S1]。）

### Kimi K2.5 / K2.7 Code対応におけるMLAとカーネル最適化

Infireの開発過程において、初期のLlama 3.1-8B（単一GPU）から、Llama 4 Scout（4x H100 GPU構成）、そして最新の複合モデルであるKimi K2.5およびKimi K2.7 Code（8x H200 GPU構成）へと対応モデルが進化していきました [S1]。

特にKimi K2.5 / K2.7 Codeアーキテクチャの導入にあたっては、従来モデル（Llamaシリーズなど）との構造的差異に対応するための高度な最適化が行われました [S1]。

1. **Multi-head Latent Attention (MLA) への対応**: 従来のMulti-Head Attention (MHA) ではヘッドごとに完全なKey/Valueベクトルをキャッシュするため、メモリ消費が極めて巨大でした [S1]。Kimiモデルが採用するMLAは、各トークンに対して「低次元の潜在KVベクトル（latent KV vector）」と「位置エンコーディング用Key」のみを圧縮してキャッシュします [S1]。Infireはこの軽量なメモリ構造を保持・伝送できるようにKVキャッシュエンジンのレイアウトを再設計しました [S1]。
2. **Mixture of Experts (MoE) のルーティング最適化**: Llama 4 Scoutが1トークンあたり1つのエキスパートを選択するのに対し、Kimi K2.5は複数のエキスパートを選択して組み合わせます [S1]。Infireでは、複数GPUに分散されたエキスパート間での計算・通信協調を最適化しました [S1]。
3. **AIエージェントによるカーネルチューニングとパイプライン並列化**: Prefillフェーズの応答性能を高めるため、開発チームはAIエージェントを活用してGPUカーネルのチューニングとベンチマークテストを反復実行しました [S1]。また、プロンプト処理リクエストをインターリーブ（交互配置）させることで、パイプライン並列（PP）の各GPUステージが休止することなく並行して稼働するようパイプラインのパイプライン効率を大幅に向上させました [S1]。

8x H200 GPUを搭載した環境での社内標準ベンチマークにおいて、Infireは高いコンカレンシー（並行リクエスト数）条件下でSGLang 0.5.18と比較し、**Prefillスループットで最大約44%高速**、**Decodeスループットで最大約14%高速**という優れた数値を達成し、First Token出力時間（TTFT）の大幅な短縮を実証しました [S1]。

## 4. アーキテクチャ図

```mermaid
flowchart TD
    subgraph ClientLayer["クライアント層"]
        Client["ユーザー / アプリケーション"]
    end

    subgraph RouterLayer["ルーター層"]
        Router["infire-server-router
(HTTPリクエスト受領 / ID・Seed生成)"]
    end

    subgraph PrefillCluster["Prefill サーバー (8x H200 / TP4 PP2)"]
        PrefillServer["infire-server (--mode=prefill)
[Compute-Bound / GEMM並列計算]"]
        PrefillKV["GPU VRAM (KV Cache Page Allocation)"]
    end

    subgraph DecodeCluster["Decode サーバー (8x H200 / TP8 PP1)"]
        DecodeServer["infire-server (--mode=decode)
[Memory-Bound / 逐次トークン生成]"]
        DecodeKV["GPU VRAM (Destination Buffer)"]
    end

    subgraph Network["高速ノード間ネットワーク"]
        RDMA["Mooncake Transfer Engine
(RDMA over InfiniBand 400Gb/s)"]
    end

    Client -->|"1. HTTP POST /v1/completions"| Router
    Router -->|"2a. Prefillリクエスト転送"| PrefillServer
    Router -->|"2b. Decodeリクエスト転送"| DecodeServer
    PrefillServer -->|"3. Prompt計算 & y0生成"| PrefillKV
    DecodeServer -->|"4. PUT /prefills/id/destination"| PrefillServer
    PrefillKV -->|"5. RDMAダイレクト転送 (FP8)"| RDMA
    RDMA --> DecodeKV
    PrefillServer -->|"6. キャッシュ解放 & レシート返却"| DecodeServer
    DecodeServer -->|"7. y0出力 & y1..yn ストリーミング生成"| Router
    Router -->|"8. レスポンス返送"| Client
```

上記のアーキテクチャ図は、Infireにおける「Prefill/Decode分離（PD分離）推論」のリクエスト処理フローを示しています。

1. **クライアント**からのHTTPリクエストはまず **infire-server-router**（ルーター）に届きます。
2. ルーターはリクエストIDを採番し、同一の入力を **Prefill サーバー** と **Decode サーバー** の双方に非同期で送信します。
3. 計算リソース重視（TP4/PP2構成）の **Prefill サーバー** はプロンプト全体を一括処理してGPU VRAM上にKVキャッシュを作成し、最初のトークン y₀ を生成します。
4. メモリ帯域重視（TP8/PP1構成）の **Decode サーバー** は自身で必要なメモリ領域を計算し、PUTリクエストで転送先アドレス情報（destination）をPrefill サーバーへ通知します。
5. **Mooncake Transfer Engine** を介して、CPUやホストメモリを経由することなく、InfiniBand RDMA（400 Gb/s）によってPrefill側のGPU VRAMからDecode側のGPU VRAMへKVキャッシュ（FP8精度）が直接転送されます。
6. 転送確認後、Prefill サーバーは不要となったメモリページを即座に解放します。
7. **Decode サーバー** は y₀ に続けて y₁, y₂... とトークンを順次生成し、ルーター経由でクライアントへリアルタイムにストリーミング返送します。

## 5. 従来技術との比較

### 推論エンジン比較表

| 比較項目 | Infire (Cloudflare) | vLLM (v0.10.0時点) | SGLang (v0.5.18時点) |
|---|---|---|---|
| **実装言語** | Rust [S1, S2] | Python (一部C++/CUDA) [S2] | Python / C++ [S1] |
| **分離推論 (PD Disaggregation)** | サポート (Mooncake RDMA連携) [S1] | 限定的 / コミュニティ開発中 | サポート (Mooncake連携) [S1] |
| **CPUオーバーヘッド** | 極めて低（ネイティブ実行、GCなし） [S2] | 中〜高（Python実行・gVisor依存） [S2] | 中（Python環境） |
| **エッジ/マルチテナント安全性** | 高（軽量プロセス・サンドボックス不要） [S2] | 要gVisor等（オーバーヘッド大） [S2] | 要コンテナ隔離等 |
| **Prefill性能 (対SGLang)** | 高コンカレンシー下で最大 ~44% 高速 [S1] | - | 基準 (SGLang 0.5.18) [S1] |
| **Decode性能 (対SGLang)** | 高コンカレンシー下で最大 ~14% 高速 [S1] | - | 基準 (SGLang 0.5.18) [S1] |
| **新規モデル追従性・コミュニティ** | 限定的（研究プロジェクト・オープンソース参考実装） [S1] | 極めて巨大・最新モデル即時対応 [S1, S2] | 非常に巨大・迅速な機能追加 [S1] |

### どのような場合にどれを選ぶべきか

- **Infire を参考にすべき場合**: 
  Rustを用いた型安全・メモリ安全な高効率推論サーバーの設計パターンを学びたい場合や、RDMAを活用した独自のPrefill/Decode分離システムをC++/Pythonのオーバーヘッドなしに実装したいシステムアーキテクトに最適です [S1]。ただし、最新モデルへの追従はコミュニティ主導のエンジンに譲るため、プロダクション導入には自社でのモデル実装能力が必要です [S1]。

- **vLLM を選ぶべき場合**: 
  多様なオープンソースモデル（HuggingFaceに公開されているモデル等）を標準的な標準データセンター環境や単一ノードで即座にデプロイし、実績のある大規模コミュニティのサポートを受けたい一般的な企業・プロダクト開発に適しています [S2]。

- **SGLang を選ぶべき場合**: 
  複雑なプロンプト構造、Agentワークロード、PD分離構成を含む最先端のサービング機能をPython環境でフル活用し、高い推論スループットを得たい大規模AIプラットフォーム事業者に適しています [S1]。

## 6. メリット・デメリット

### メリット

- Rust言語による卓越した制御性: PythonのGILやガベージコレクションがなく、CPUオーバーヘッドを極限まで削減可能 [S2]。
- サンドボックス不要の安全性と高速起動: gVisor等の仮想化層が不要なため、起動時間が短縮され、CPUリソース競合を防止 [S2]。
- RDMAを活用したPrefill/Decode分離: ネットワーク経由のGPU Memory to GPU Memory転送により、Time to First Token (TTFT) とDecode遅延を最小化 [S1]。
- 高コンカレンシー下での優位性: SGLang 0.5.18と比較してPrefillで最大~44%、Decodeで最大~14%の高速化を達成 [S1]。
- 高度なアテンション構造のサポート: Kimi K2.5/K2.7に採用されているMLA (Multi-head Latent Attention) など、メモリ効率の高い形式に対応 [S1]。

### デメリット・注意点

- 最新モデル追従の遅れ: オープンソースコミュニティの規模がvLLMやSGLangより小さく、新モデル対応が1世代遅れる可能性がある [S1]。
- アプリ層認証の未実装: 現状のPD分離構成（Prefill-Decode通信）にはアプリ層認証が含まれておらず、閉じたプライベートネットワーク内での運用が必須 [S1]。
- サポート制度・精度の限定性: PD分離でのKVキャッシュ転送は現状FP8精度のみのサポートに限定されている [S1]。
- 開発・メンテナンスコスト: Python系MLエコシステムとの乖離があるため、独自モデルやカスタムカーネルの追加に高いRust/CUDA技術力が要求される [S1, S2]。

## 7. 実際の利用シーン

1. **エッジコンピューティング環境における低レイテンシAI APIサービス**
- **状況**: 世界中に分散されたノード（エッジノード）上で、他のWebセキュリティサービス等と同一サーバー内でLLM推論を低リソースかつ安全に提供したい場合 [S2]。
- **メリット**: gVisorによる重い仮想化層が不要になるため、CPUコアの奪い合いが解消され、メモリ使用量とレスポンス遅延が大幅に削減されます [S2]。

2. **大量の長文入力（プロンプト）が殺到するエンタープライズ向け検索・要約基盤**
- **状況**: 数万トークンにおよぶ契約書やコードベースの解析（Prefill重み付けが高いワークロード）が大量の並列リクエストとして発生する状況 [S1]。
- **メリット**: Prefill専用ノードを独立させて計算パワーを集中させ、RDMAで Decode ノードへKVキャッシュを即座に引き継ぐことで、ユーザーの体感待機時間（TTFT）を劇的に改善できます [S1]。

3. **GPUコスト削減を目指すハイレベルなAIインフラプラットフォーム**
- **状況**: GPUリソースの調達コストが重荷となっており、同一ハードウェア（例: 8x H200ノード群）から最大限のスループットを引き出したい場合 [S1, S2]。
- **メリット**: 高並行環境でSGLang比最大44%向上という高効率スループットを発揮し、より少ないGPUノード数で同一のリクエスト量を捌くことが可能になります [S1, S2]。

## 8. 実装例・ハンズオン

InfireのPrefill/Decode分離構成において、DecodeサーバーからPrefillサーバーに対して送信されるKVキャッシュ転送先指定（Destination）の通信データ構造と、リクエスト処理の疑似フロー例を示します。（※以下は概念を確かめるための疑似コードおよびAPI仕様例です [S1]。）

```json
// Decode サーバーから Prefill サーバーへの Destination 通知リクエスト (HTTP PUT /prefills/<request-id>/destination)
{
  "version": 1,
  "destination": {
    "prompt_token_count": 2048,
    "prefill_token_count": 2048,
    "prompt_token_digest": "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "layout": {
      "protocol_version": 1,
      "layout_version": 1,
      "architecture": "kimi_k2",
      "cache_dtype": "fp8_e4m3",
      "tokens_per_page": 64,
      "layer_count": 61,
      "row_width": 576,
      "row_bytes": 576,
      "page_bytes": 2248704,
      "tensor_parallel_size": 8,
      "pipeline_parallel_size": 1
    },
    "mooncake": {
      "endpoint": "192.168.1.100:15123",
      "ranks": [
        {
          "rank": 0,
          "pages": [
            { "logical_page": 0, "physical_page": 42, "address": "0x1000000000", "valid_tokens": 64 }
          ]
        }
      ]
    }
  }
}
```

```rust
// Rust (Infire) におけるKVキャッシュ検証とRDMA転送開始の疑似ロジック
async fn handle_destination_put(
    req_id: String,
    dest_info: DestinationPayload,
    prefill_state: Arc<PrefillEngineState>,
) -> Result<HttpResponse, Error> {
    // 1. プロンプトのダイジェストとトークン数の整合性を検証
    let cache_entry = prefill_state.get_pending_cache(&req_id)
        .ok_or_else(|| Error::NotFound("Request ID not found or timed out"))?;
    
    if cache_entry.digest != dest_info.destination.prompt_token_digest {
        return Err(Error::BadRequest("Token digest mismatch"));
    }

    // 2. キャッシュレイアウト (FP8, Page Size等) の互換性チェック
    validate_layout_compatibility(&cache_entry.layout, &dest_info.destination.layout)?;

    // 3. Mooncake RDMA エンジンを呼び出して GPU メモリ間直接転送を実行
    let rdma_status = prefill_state.mooncake_client.transfer_gpu_to_gpu(
        &dest_info.destination.mooncake.endpoint,
        &cache_entry.gpu_pages,
        &dest_info.destination.mooncake.ranks,
    ).await?;

    // 4. 転送完了後、Prefill側のKVキャッシュページを即座に解放
    prefill_state.release_cache_pages(cache_entry.page_ids);

    // 5. レスポンスレシート（最初のトークン y0 等）をDecode側へ返却
    Ok(HttpResponse::Ok().json(TransferReceipt {
        version: 1,
        request_id: req_id,
        transferred_tokens: dest_info.destination.prompt_token_count,
        transferred_bytes: rdma_status.bytes_transferred,
        first_token: cache_entry.first_sampled_token,
    }))
}
```

## 9. 関連技術

- **Mooncake**: 分離推論（PD Disaggregation）において、GPUメモリ間のKVキャッシュをRDMAネットワーク経由で超高速転送するための転送エンジンライブラリ [S1]。
- **vLLM**: 広く使われているPython製のオープンソースLLM推論エンジン。InfireはvLLMの持つエッジ環境でのCPU/gVisorオーバーヘッド問題の克服を目指して開発された [S2]。
- **SGLang**: 高速なLLMサービングエンジン。InfireのPD分離性能ベンチマークにおける比較対象であり、Infireは高コンカレンシー下でこれを上回る性能を示した [S1]。
- **Omni**: Cloudflare内部のモデルスケジューリング基盤。CUDAフックによるメモリオーバーコミットや軽量プロセス隔離により、1つのGPU上で複数モデルをコホスティング・切替運用する [S1, S3]。
- **Unweight**: LLMのBF16重みの指数（Exponent）部を可逆ハフマン圧縮し、GPU shared memory上で伸長しながら計算する技術。Infire等の推論エンジンのメモリアクセスネックを解消する [S1, S4]。

## 10. 理解度確認問題

??? question "Q1. LLM推論における「Prefillフェーズ」と「Decodeフェーズ」のそれぞれのハードウェア的ボトルネックの組み合わせとして正しいものはどれか？"
    Prefillフェーズは『計算能力（Compute-bound）』、Decodeフェーズは『メモリ帯域幅（Memory-bound）』がボトルネックとなる。Prefillは全トークンを一括で並列行列計算（GEMM）できるため計算コア依存であり、Decodeは1トークンずつ過去の重みやKVキャッシュを読み出す必要があるためメモリバス帯域依存となるため [S1, S4]。

??? question "Q2. Cloudflareが従来のPython製エンジン（vLLM）をエッジノードで運用する際に発生していた性能上の問題点と、Rust製Infireによる解決策の組み合わせはどれか？"
    Pythonプロセスを他サービスと同居させるためにgVisor仮想化層（サンドボックス）が必要となり、最大2.5 CPUコアを消費して遅延と起動時間が増大していた。Rust言語を採用してネイティブプロセスとして安全に実行できるようにしたことで、仮想化オーバーヘッドを排除し低レイテンシと高速起動を実現した [S2]。

??? question "Q3. InfireのPrefill/Decode分離構成において、PrefillサーバーからDecodeサーバーへKVキャッシュを転送する際、通信効率を高めるために使用されている技術・形式のセットはどれか？"
    Mooncake Transfer Engine（RDMA通信）および FP8 精度形式。CPUメモリを経由せずネットワークカード（NIC）を介してGPUメモリ間で直接データを転送し、データ形式をFP8とすることで転送データ量をBF16の半分に削減している [S1]。

## 確認できた事実と AI による推論

### 情報源で確認できた事実

- InfireはCloudflareが開発したRust製の高効率LLM推論エンジンであり、GitHub上にオープンソース（リファレンス実装）として公開されている [S1, S2]。 [S1, S2]
- gVisor上で動作するvLLMはフルロード時に最大2.5 CPUコアを消費し、他サービスとCPU時間を奪い合う課題があった [S2]。 [S2]
- 8x H200 GPUノードでのKimi K2.7 Codeを用いた社内ベンチマークにおいて、Infireは高コンカレンシー下でSGLang 0.5.18と比較し、Prefillスループットで最大約44%、Decodeスループットで最大約14%高速であった [S1]。 [S1]
- InfireのPrefill/Decode分離構成は、ルーター（infire-server-router）、Prefillサーバー、Decodeサーバーの3つの独立したプロセスから構成される [S1]。 [S1]
- Mooncake Transfer Engineを利用したKVキャッシュのRDMA転送により、CPUメモリをステージングとして経由することなくGPUメモリ間直接転送が実行される [S1]。 [S1]
- InfireのPD分離構成におけるKVキャッシュ転送はFP8精度（fp8_e4m3）に対応しており、データサイズをBF16の半分に抑えている [S1]。 [S1]
- InfireはCUDA非同期コピーとJITコンパイルの並列化により、Llama-3-8B-Instructモデルのディスクからの起動時間を4秒未満に抑えている [S2]。 [S2]

### AI による推論・補足

- Infireの開発によって得られた低レベルなGPUメモリ制御やカーネル最適化の設計知見は、オープンソースとして成果を共有されただけでなく、Cloudflare内部のモデルスケジューリング基盤「Omni」や重み圧縮技術「Unweight」といった後続のAIインフラ技術の研究開発へ直接寄与していると推論できる [S1, S3, S4]。
- InfireのPrefill/Decode分離通信においてアプリ層の認証が含まれていないのは、データセンター内の完全に隔離された内部プライベートネットワーク（InfiniBand等）での運用を前提として設計されているためと推測される [S1]。

### 不明な点・今後確認すべき点

- Infireのオープンソースリポジトリ（github.com/cloudflareresearch/infire）における将来のロードマップや外部コミュニティからのコントリビューション受入態勢の最新詳細 [S1]。
- InfireがH100 / H200以外のGPUアーキテクチャ（AMD InstinctシリーズやIntel Gaudi等）をサポートしているか、またはサポートする予定があるか [S1, S2]。
- Mooncake以外の転送エンジン（NVIDIA NVSwitchや他のカスタムRDMAライブラリ等）との互換性・置き換え可能性 [S1]。

## 11. 参考資料

| 記号 | 種別 | 資料 |
|---|---|---|
| S1 | 中心記事・公式 | [Open-sourcing Infire: Lessons from building an inference engine in Rust](https://blog.cloudflare.com/open-sourcing-infire) |
| S2 | 追加調査・公式 | [How we built the most efficient inference engine for Cloudflare’s network](https://blog.cloudflare.com/cloudflares-most-efficient-ai-inference-engine) |
| S3 | 追加調査・公式 | [How Cloudflare runs more AI models on fewer GPUs: A technical deep-dive](https://blog.cloudflare.com/how-cloudflare-runs-more-ai-models-on-fewer-gpus) |
| S4 | 追加調査・公式 | [Unweight: how we compressed an LLM 22% without sacrificing quality](https://blog.cloudflare.com/unweight-tensor-compression) |
