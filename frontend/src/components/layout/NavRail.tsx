import React from 'react';
import {
  Feather,
  FileText,
  History,
  Moon,
  NotebookPen,
  Settings2,
  SlidersHorizontal,
  Sun,
  TableProperties,
  Terminal,
  type LucideIcon,
} from 'lucide-react';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useUpdateStore } from '../../stores/useUpdateStore';
import { useViewportStore, type LeftStudioTab } from '../../stores/useViewportStore';

/** The first three lead to a finished page; the others are only needed for some of them. */
const STEPS: Array<{ id: LeftStudioTab; label: string; icon: LucideIcon; optional?: boolean }> = [
  { id: 'document', label: '文稿', icon: FileText },
  { id: 'paper', label: '纸张', icon: NotebookPen },
  { id: 'writer', label: '笔迹', icon: Feather },
  { id: 'form', label: '填表', icon: TableProperties, optional: true },
  { id: 'refine', label: '精调', icon: SlidersHorizontal, optional: true },
];

export const NavRail: React.FC = () => {
  const leftTab = useViewportStore((s) => s.leftTab);
  const inspectorOpen = useViewportStore((s) => s.inspectorOpen);
  const setLeftTab = useViewportStore((s) => s.setLeftTab);
  const setInspectorOpen = useViewportStore((s) => s.setInspectorOpen);
  const serialDrawerOpen = useViewportStore((s) => s.serialDrawerOpen);
  const setSerialDrawerOpen = useViewportStore((s) => s.setSerialDrawerOpen);
  const theme = useViewportStore((s) => s.theme);
  const toggleTheme = useViewportStore((s) => s.toggleTheme);
  const openModal = useViewportStore((s) => s.openModal);
  const openSettings = useViewportStore((s) => s.openSettings);

  const updateWaiting = useUpdateStore((s) => Boolean(s.status?.latest_version ?? s.status?.ready_version));

  const hasPageRules = useDocumentLayoutStore((s) => s.config.page_rules.strategy !== 'uniform');
  const hasRegions = useDocumentLayoutStore((s) => s.config.regions.length > 0);

  const currentStep = STEPS.find((s) => s.id === leftTab);

  return (
    <nav className="nav-rail" aria-label="主导航">
      <div className="brand-mark" title="墨迹工坊 InkCraft" aria-hidden="true">
        墨
      </div>

      <div
        className={`rail-group rail-steps ${inspectorOpen ? 'is-open' : ''} ${currentStep?.optional ? 'in-optional' : ''}`}
        style={{ '--step': STEPS.findIndex((s) => s.id === leftTab) } as React.CSSProperties}
      >
        {STEPS.map(({ id, label, icon: Icon, optional }, i) => {
          const active = inspectorOpen && leftTab === id;
          const marked = (id === 'paper' && hasPageRules) || (id === 'form' && hasRegions);
          return (
            <button
              key={id}
              type="button"
              className={`rail-btn ${active ? 'active' : ''} ${optional && !STEPS[i - 1].optional ? 'starts-optional' : ''}`}
              aria-expanded={active}
              aria-controls="inspector"
              title={active ? `收起${label}设置` : `${label}设置${optional ? '（可选）' : ''}`}
              onClick={() => (active ? setInspectorOpen(false) : setLeftTab(id))}
            >
              <Icon size={20} strokeWidth={1.8} />
              <span>{label}</span>
              {marked && <span className="tab-badge" />}
            </button>
          );
        })}
      </div>

      <div className="rail-group rail-bottom">
        <button
          type="button"
          className="rail-btn"
          title="书写历史：写过什么、用时，也可重写 (Alt+4)"
          onClick={() => openModal('history')}
        >
          <History size={18} strokeWidth={1.8} />
          <span>历史</span>
        </button>
        <button
          type="button"
          className={`rail-btn ${serialDrawerOpen ? 'active' : ''}`}
          aria-pressed={serialDrawerOpen}
          title="查看与写字机的串口通信"
          onClick={() => setSerialDrawerOpen(!serialDrawerOpen)}
        >
          <Terminal size={18} strokeWidth={1.8} />
          <span>日志</span>
        </button>
        <button
          type="button"
          className="rail-btn"
          title={theme === 'dark' ? '切换为浅色界面' : '切换为深色界面'}
          onClick={toggleTheme}
        >
          {theme === 'dark' ? (
            <Sun size={18} strokeWidth={1.8} />
          ) : (
            <Moon size={18} strokeWidth={1.8} />
          )}
          <span>{theme === 'dark' ? '浅色' : '深色'}</span>
        </button>
        <button
          type="button"
          className="rail-btn"
          title={updateWaiting ? '设置（有新版本）' : '设置：外观、提醒、演示与仿真、AI、备份和更新'}
          onClick={() => openSettings(updateWaiting ? 'about' : undefined)}
        >
          <Settings2 size={18} strokeWidth={1.8} />
          <span>设置</span>
          {updateWaiting && <span className="tab-badge" />}
        </button>
      </div>
    </nav>
  );
};
