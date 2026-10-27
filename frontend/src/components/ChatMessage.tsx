import LinkedText from "./LinkedText";

interface Props {
  role: string;
  content: string;
  imageUrl?: string;
  pending?: boolean;
}

export default function ChatMessage({ role, content, imageUrl, pending }: Props) {
  const isUser = role === "user";
  const isImagePlaceholder = content.startsWith("[图片");
  return (
    <div className={`chat-row ${isUser ? "from-user" : "from-bot"}`}>
      <div className={`chat-bubble ${isUser ? "user" : "bot"} ${pending ? "pending" : ""}`}>
        {imageUrl ? <img className="chat-image" src={imageUrl} alt={content} /> : null}
        {isImagePlaceholder && !imageUrl ? (
          <div className="chat-image-chip">
            <span aria-hidden>🖼</span>
            <span>{content.replace(/^\[图片：?/, "").replace(/\]$/, "")}</span>
          </div>
        ) : (
          <div className="chat-text">
            <LinkedText text={content} />
          </div>
        )}
      </div>
    </div>
  );
}
