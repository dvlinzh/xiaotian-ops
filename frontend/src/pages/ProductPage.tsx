import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, ApiError } from "../api";
import type { ProductDetail } from "../types";

export default function ProductPage() {
  const { id } = useParams();
  const [product, setProduct] = useState<ProductDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const productId = Number(id);
    if (!Number.isFinite(productId)) {
      setError("产品不存在");
      return;
    }
    api
      .product(productId)
      .then(setProduct)
      .catch((err) => {
        setError(err instanceof ApiError ? err.message : "产品加载失败");
      });
  }, [id]);

  return (
    <div className="product-page">
      <header className="customer-head">
        <div>
          <strong>{product?.name ?? "产品详情"}</strong>
          <span className="muted small">
            {product?.category_label ?? "门票"} · 天天周末
          </span>
        </div>
        <Link className="ghost-button" to="/">
          返回对话
        </Link>
      </header>
      <main className="product-body">
        {error ? <div className="inline-error">{error}</div> : null}
        {product ? (
          <>
            <p>{product.description || "暂无产品说明。"}</p>
            <p>
              参考价 <b>¥{product.price.toFixed(2)}</b>
              <span className="muted small"> · 具体价格以页面为准</span>
            </p>
            <h3>可预约日期</h3>
            {product.available_dates.length > 0 ? (
              <ul className="product-slots">
                {product.available_dates.map((slot) => (
                  <li key={slot.date}>
                    <span>{slot.date}</span>
                    <span className="muted small">余位 {slot.remaining}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted small">暂无可预约日期，请稍后再看。</p>
            )}
            <p className="muted small">
              具体价格与余位以页面为准；下单或改期请回到对话告诉我。
            </p>
          </>
        ) : null}
      </main>
    </div>
  );
}
