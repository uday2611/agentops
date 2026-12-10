export type Provider = 'openai' | 'gemini' | 'ollama' | 'demo'
export type Choice = { provider: Provider; model: string }
export type ProviderConfig = { provider: Provider; models: string[]; configured: boolean }
export type User = { id: string; name: string; email: string }
export type Workspace = { id: string; name: string; demo: boolean; role: 'owner' | 'editor' | 'viewer' }
export type EvaluationConfig = { metrics: string[]; threshold: number; weights: Record<string, number>; judge?: Choice | null; embedding?: Choice | null }
export type Agent = Choice & {
  id: string; name: string; description: string; instructions: string; kind: string;
  temperature: number; max_tokens: number; timeout: number; retries: number;
  tools: string[]; knowledge: string[]; memory: boolean; evaluation: EvaluationConfig; dataset_id?: string | null; revision?: number
  sample?: { order: number; prompt: string; context: string[]; reference: string | null }
}
export type TestCase = {
  id?: string; prompt: string; reference?: string | null; context: string[]; output_format?: string | null;
  schema_definition?: Record<string, unknown> | null; expected_tools?: { tool: string; arguments: object }[] | null;
  metadata?: Record<string, unknown>
}
export type Dataset = { id: string; name: string; description: string; case_count: number; cases?: TestCase[] }
export type Metric = { id: string; metric: string; score: number | null; explanation: string; method: string; evidence: object[] }
export type Evaluation = { id: string; created_at: string; execution_id: string; score: number | null; passed: boolean | null; config: EvaluationConfig; metrics: Metric[] }
export type Execution = Choice & {
  id: string; agent_id: string; correlation_id: string; status: string; created_at: string; started_at?: string | null;
  finished_at?: string | null; case: TestCase; output: string | null; error: string | null; latency_ms: number | null;
  input_tokens: number | null; output_tokens: number | null; estimated_cost: number | null;
  events?: { id: string; type: string; status: string; duration_ms: number | null; details: object; created_at: string }[];
  evaluations?: Evaluation[]
}
export type Aggregate = {
  total: number; successful: number; failed: number; latency_ms: number | null; tokens: number | null;
  input_tokens: number | null; output_tokens: number | null; estimated_cost: number | null; score: number | null;
  average_tokens: number | null; cost_per_successful_task: number | null;
  hallucination_rate: number | null; hallucination_coverage: number; token_coverage: number; cost_coverage: number
}
export type Stats = Aggregate & { label: string }
export type Analytics = { summary: Aggregate; daily: Stats[]; monthly: Stats[]; models: Stats[]; agents: Stats[];
  latency: { label: string; total: number }[]; recent: Execution[] }
export type Benchmark = { id: string; name: string; kind: string; created_at: string;
  config: { agent: string; dataset: string; models: Choice[]; evaluation: EvaluationConfig };
}
export type BenchmarkStats = Pick<Aggregate, 'total' | 'failed' | 'latency_ms' | 'score' | 'estimated_cost' | 'input_tokens' | 'output_tokens'> & {
  cases: number; finished: number; passed: number; unscored: number; cancelled: number; elapsed_ms: number | null; failure_rate: number | null;
  correctness: number | null; relevance: number | null; faithfulness: number | null
}
export type BenchmarkDetail = Benchmark & { summary: BenchmarkStats; models: (Choice & BenchmarkStats)[];
  results: (Execution & { score: number | null; passed: boolean | null; case_key: string; metrics: Metric[] })[] }
