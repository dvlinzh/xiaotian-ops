import { api, getToken, loadUser, saveAuth } from "../api";
import type { User } from "../types";
import { loadIdentity } from "./identities";

// 后台不做登录：本地没有会话时，用 seed 里的演示账号换一个 token。
// 临时身份，接入账号体系后删除本文件与 AdminShell 中的调用。
export async function ensureSession(): Promise<User> {
  const token = getToken();
  const cached = loadUser();
  if (token && cached) return cached;

  const identity = loadIdentity();
  const session = await api.login(identity.email, identity.password);
  saveAuth(session.access_token, session.user);
  return session.user;
}
