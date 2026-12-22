import React, { useEffect, useRef } from 'react';
import { Check, X } from 'lucide-react';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { GUIDE_STEPS, useGuideStore, type GuideStep } from '../../stores/useGuideStore';
import { useMachineStore } from '../../stores/useMachineStore';
import { useViewportStore } from '../../stores/useViewportStore';
import { useWriterStore } from '../../stores/useWriterStore';
import { isDemoWriter, setDemoMode } from '../../utils/demoMode';
import { isJobLockedState } from '../../utils/machineLabels';

const STEP_LABEL: Record<GuideStep, string> = {
  writer: '选书写者',
  document: '导入文稿',
  simulate: '仿真试写',
  connect: '连接写字机',
};

interface Advice {
  text: string;
  actions?: Array<{ label: string; run: () => void }>;
}

const showTab = (tab: 'writer' | 'document') => useViewportStore.getState().setLeftTab(tab);
const showMachinePanel = () => useViewportStore.getState().setMachinePanelOpen(true);

const openSample = () => {
  if (useViewportStore.getState().appMode !== 'demo' && !setDemoMode(true)) return;
  showTab('document');
  void useDocumentLayoutStore.getState().selectDocument('doc_demo');
};

/** What to do next, from the state the app is really in. Never connects, moves or switches a machine. */
function useAdvice(step: GuideStep | undefined): Advice {
  const demo = useViewportStore((s) => s.appMode === 'demo');
  const hasOwnWriter = useWriterStore((s) => s.writers.some((w) => !isDemoWriter(w)));
  const hasLayout = useDocumentLayoutStore((s) => s.layout !== null);
  const composing = useDocumentLayoutStore((s) => s.composing);
  const machineState = useMachineStore((s) => s.machineState);
  const mock = useMachineStore((s) => s.mock);
  const offline = machineState === 'DISCONNECTED' || machineState === 'ERROR';

  switch (step) {
    case 'writer':
      if (demo || hasOwnWriter) {
        return {
          text: '在左侧「笔迹」中点选一位书写者，文稿会用这个人的笔迹来写。',
          actions: [{ label: '打开笔迹列表', run: () => showTab('writer') }],
        };
      }
      return {
        text: '还没有个人笔迹。可以先用内置的演示笔迹（会打开演示模式），也可以导入或构建自己的 .hwfont 文件。',
        actions: [
          {
            label: '用演示笔迹',
            run: () => {
              if (setDemoMode(true)) showTab('writer');
            },
          },
          { label: '导入或构建笔迹', run: () => showTab('writer') },
        ],
      };

    case 'document':
      return {
        text: '导入 Word、PDF、Markdown 或 TXT 文件，也可以直接输入文字。手边没有文件时，用自带示例（会打开演示模式）。',
        actions: [
          { label: '导入文稿', run: () => showTab('document') },
          { label: '用自带示例', run: openSample },
        ],
      };

    case 'simulate':
      if (!offline && !mock) {
        return {
          text: '现在连着真实写字机。仿真试写前，请先在写字机面板中自己点「断开」；引导不会替你断开或切换。',
          actions: [{ label: '打开写字机面板', run: showMachinePanel }],
        };
      }
      if (!hasLayout) {
        return composing
          ? { text: '正在排版，完成后就可以仿真试写。' }
          : {
              text: '先打开一份文稿，再仿真试写。',
              actions: [{ label: '打开文稿面板', run: () => showTab('document') }],
            };
      }
      if (offline && !mock) {
        return {
          text: '仿真由程序模拟写字机，不会驱动真实的机器。先打开仿真模式。',
          actions: [
            {
              label: '打开仿真模式',
              run: () => {
                useMachineStore.getState().setMock(true);
                showMachinePanel();
              },
            },
          ],
        };
      }
      if (offline) {
        return {
          text: '仿真模式已打开，不会驱动真实的机器。在写字机面板中点「连接」，连上仿真机。',
          actions: [{ label: '打开写字机面板', run: showMachinePanel }],
        };
      }
      if (machineState === 'ALARM' || machineState === 'ESTOPPED') {
        return {
          text: '仿真机已锁定，真实的机器没有动。在写字机面板中解锁后，再点右下角「开始书写」。',
          actions: [{ label: '打开写字机面板', run: showMachinePanel }],
        };
      }
      if (isJobLockedState(machineState)) {
        return { text: '正在仿真书写，真实的机器不会动。写完后这一步自动完成，可以试试「暂停」和「续写」。' };
      }
      return { text: '已连上仿真机。点右下角「开始书写」，看它把这一页写完；真实的机器不会动。' };

    case 'connect':
      if (!offline && mock) {
        return {
          text: '现在连着的是仿真机。请先在写字机面板中点「断开」，再连接真实写字机。',
          actions: [{ label: '打开写字机面板', run: showMachinePanel }],
        };
      }
      if (mock) {
        return {
          text: '仿真模式还开着。连接真实写字机前，先关闭仿真模式。',
          actions: [{ label: '关闭仿真模式', run: () => useMachineStore.getState().setMock(false) }],
        };
      }
      return {
        text:
          '接好 USB 线和电源，在写字机面板中核对机型后自己点「连接」。连接时笔会抬起，请先让开笔架。' +
          '急停在窗口右上角，运动中按 Esc 也会急停；手边另外备好断电开关。还没有写字机可以先跳过。',
        actions: [{ label: '打开写字机面板', run: showMachinePanel }],
      };

    default:
      return { text: '四步都完成了。正式书写前，先对好零点并做一次外框试跑。之后可在「设置」中重新打开引导。' };
  }
}

/**
 * First steps for a new user. It sits in the page below the top bar instead of over it, so it can
 * never cover the E-STOP, and it handles no keys.
 */
export const GuideStrip: React.FC = () => {
  const open = useGuideStore((s) => s.open);
  const done = useGuideStore((s) => s.done);
  const close = useGuideStore((s) => s.close);
  const reopened = useGuideStore((s) => s.reopened);
  const machineState = useMachineStore((s) => s.machineState);
  const mock = useMachineStore((s) => s.mock);

  const current = GUIDE_STEPS.find((step) => !done.includes(step));
  const advice = useAdvice(current);
  const ref = useRef<HTMLElement>(null);

  useEffect(() => {
    if (reopened > 0) ref.current?.focus();
  }, [reopened]);

  const writing = isJobLockedState(machineState);
  // Nothing but the job matters while a real machine is writing
  if (!open || (writing && !mock)) return null;

  return (
    <section ref={ref} className="guide-strip" aria-label="首次使用引导" tabIndex={-1}>
      <ol className="guide-steps">
        {GUIDE_STEPS.map((step, i) => {
          const isDone = done.includes(step);
          return (
            <li
              key={step}
              className={isDone ? 'is-done' : step === current ? 'is-current' : undefined}
              aria-current={step === current ? 'step' : undefined}
            >
              <span className="guide-mark">
                {isDone ? <Check size={12} role="img" aria-label="已完成" /> : i + 1}
              </span>
              {STEP_LABEL[step]}
            </li>
          );
        })}
      </ol>
      <p className="guide-text" aria-live="polite">
        {advice.text}
      </p>
      <div className="guide-actions">
        {advice.actions?.map((action, i) => (
          <button
            key={action.label}
            type="button"
            className={`btn btn-sm ${i === 0 ? 'btn-primary' : ''}`}
            disabled={writing}
            onClick={action.run}
          >
            {action.label}
          </button>
        ))}
        <button type="button" className="btn btn-sm" onClick={close}>
          <X size={13} /> {current ? '跳过引导' : '完成'}
        </button>
      </div>
    </section>
  );
};
