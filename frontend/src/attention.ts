/**
 * 会话未读变化的一根总线。
 *
 * 打开会话、回完消息之后，行内角标、一级图标、二级栏、二级导航要同时变，
 * 不能各等各的轮询。谁改了未读，就喊一声；订阅方立刻重新取数。
 */
type Listener = () => void;

const listeners = new Set<Listener>();

export function notifyAttention(): void {
  for (const listener of listeners) listener();
}

export function onAttentionChange(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
