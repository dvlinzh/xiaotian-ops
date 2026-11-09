// 工单管理（独立页）：从工作台拆出来，避免工单与会话挤在同一个视图里。
import AdminTicketBoard from "../../components/workbench/AdminTicketBoard";
import "../../workbench.css";
import "./AdminTickets.css";

export default function AdminTickets() {
  return (
    <div className="adm-page adm-tickets-page wb-app wb-app-cards">
      <header className="adm-page-head adm-tickets-head">
        <h1 className="adm-page-title">工单管理</h1>
        <span className="adm-tickets-hint">退款与改期工单 · 客服确认后手动执行</span>
      </header>
      <AdminTicketBoard />
    </div>
  );
}
