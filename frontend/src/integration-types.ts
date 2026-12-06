/** 外部接口（飞书 / 企业微信客服）：前后端共用的形状。
 *  后端在 backend/app/api/integrations.py，字段名一改两边一起改。 */

export type IntegrationKey = "feishu" | "wecom";

export type IntegrationAccount = { open_kfid: string; name: string };

export type IntegrationConfig = {
  app_id?: string;
  app_secret?: string;
  verification_token?: string;
  encrypt_key?: string;
  corp_id?: string;
  secret?: string;
  callback_token?: string;
  encoding_aes_key?: string;
  receive_url?: string;
  events?: Record<string, boolean>;
  kf_accounts?: IntegrationAccount[];
  session_manage?: boolean;
};

export type IntegrationToday = { total: number; failed: number; ignored?: number; success?: number };

export type IntegrationChannel = {
  key: IntegrationKey;
  name: string;
  status: "connected" | "disconnected";
  config: IntegrationConfig;
  missing: string[];
  today: IntegrationToday;
  last_test: { at: string | null; ok: boolean; detail: Record<string, unknown> };
  updated_by: string;
  updated_at: string | null;
};

export type IntegrationLog = {
  id: number;
  channel: IntegrationKey;
  direction: "in" | "out";
  endpoint: string;
  trigger: string;
  outcome: "success" | "failed" | "ignored";
  cost_ms: number;
  at: string;
};

export type IntegrationSummary = {
  channels: IntegrationChannel[];
  today: { total: number; failed: number; channels: number };
  last_call_at: string | null;
  operator: string;
};
