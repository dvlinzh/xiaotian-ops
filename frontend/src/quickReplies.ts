export interface QuickReply {
  id: string;
  label: string;
  text: string;
}

export interface QuickReplyGroup {
  key: string;
  label: string;
  items: QuickReply[];
}

export const QUICK_REPLY_GROUPS: QuickReplyGroup[] = [
  {
    key: "refund",
    label: "退款",
    items: [
      {
        id: "refund-rule",
        label: "退款说明",
        text: "我先帮您核对这个产品的退款规则，确认后再回复您。",
      },
      {
        id: "refund-progress",
        label: "退款进度",
        text: "退款申请已经提交，供应商/领导正在核对，有结果我会在这里回复您。",
      },
    ],
  },
  {
    key: "reschedule",
    label: "改期",
    items: [
      {
        id: "reschedule-rule",
        label: "改期说明",
        text: "改期需要按产品规则核对，我先查一下再回复您。",
      },
    ],
  },
  {
    key: "evidence",
    label: "材料",
    items: [
      {
        id: "evidence-ask",
        label: "补材料",
        text: "麻烦把就诊记录和付款凭证发我，我一起提交给供应商/领导。",
      },
      {
        id: "evidence-received",
        label: "材料已收",
        text: "材料我这边收到了，会连同您的情况说明一起交给供应商/领导。",
      },
    ],
  },
  {
    key: "complaint",
    label: "投诉",
    items: [
      {
        id: "complaint-handoff",
        label: "转主管",
        text: "理解您的心情，我已经把情况记录下来交给领导处理。",
      },
    ],
  },
  {
    key: "closing",
    label: "结束语",
    items: [
      {
        id: "closing-bye",
        label: "结束",
        text: "还有其他可以帮您的吗？没有的话我先不打扰您了。",
      },
    ],
  },
];

export const QUICK_REPLY_TOP = [
  QUICK_REPLY_GROUPS[0].items[0],
  QUICK_REPLY_GROUPS[2].items[0],
  QUICK_REPLY_GROUPS[3].items[0],
];
