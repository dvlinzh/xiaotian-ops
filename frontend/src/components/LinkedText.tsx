import { Link } from "react-router-dom";

const PRODUCT_PATH = /^\/product\/(\d+)$/;
const SPLIT_RE = /(\/product\/\d+)/g;

export default function LinkedText({ text }: { text: string }) {
  const parts = text.split(SPLIT_RE);
  return (
    <>
      {parts.map((part, index) => {
        const match = PRODUCT_PATH.exec(part);
        if (match) {
          return (
            <Link key={index} to={part} className="product-link">
              查看产品
            </Link>
          );
        }
        return <span key={index}>{part}</span>;
      })}
    </>
  );
}
