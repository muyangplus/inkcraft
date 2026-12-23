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
  Terminal,
  type LucideIcon,
} from 'lucide-react';
import { useDocumentLayoutStore } from '../../stores/useDocumentLayoutStore';
import { useUpdateStore } from '../../stores/useUpdateStore';
import { useViewportStore, type LeftStudioTab } from '../../stores/useViewportStore';

const STEPS: Array<{ id: LeftStudioTab; label: string; icon: LucideIcon }> = [
  { id: 'document', label: '文稿', icon: FileText },
  { id: 'paper', label: '纸张', icon: NotebookPen },
  { id: 'writer', label: '笔迹', icon: Feather },
  { id: 'refine', label: '精调', icon: SlidersHorizontal },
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

  const updateWaiting = useUpdateStore((s) => Boolean(s.status?.latest_version ?? s.status?.ready_version));

  const hasPageRules = useDocumentLayoutStore((s) => s.config.page_rules.strategy !== 'uniform');
  const hasRegions = useDocumentLayoutStore((s) => s.config.regions.length > 0);

  return (
    <nav className="nav-rail" aria-label="主导航">
      <div className="brand-mark" title="墨迹工坊 InkCraft" aria-hidden="true">
        墨
      </div>

      <div
        className={`rail-group rail-steps ${inspectorOpen ? 'is-open' : ''}`}
        style={{ '--step': STEPS.findIndex((s) => s.id === leftTab) } as React.CSSProperties}
      >
        {STEPS.map(({ id, label, icon: Icon }) => {
          const active = inspectorOpen && leftTab === id;
          const marked = (id === 'paper' && hasPageRules) || (id === 'refine' && hasRegions);
          return (
            <button
              key={id}
              type="button"
              className={`rail-btn ${active ? 'active' : ''}`}
              aria-expanded={active}
              aria-controls="inspector"
              title={active ? `收起${label}设置` : `${label}设置`}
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
          title={updateWaiting ? '设置（有新版本）' : '关于本软件与高级设置（含演示模式与仿真开关）'}
          onClick={() => openModal('about')}
        >
          <Settings2 size={18} strokeWidth={1.8} />
          <span>设置</span>
          {updateWaiting && <span className="tab-badge" />}
        </button>
      </div>
    </nav>
  );
};
