import React, { useEffect, useRef } from 'react';
import { telemetryBus } from '../../stores/telemetryBus';
import { useMachineStore } from '../../stores/useMachineStore';

function padCoord(val: number): string {
  const sign = val < 0 ? '-' : '';
  return sign + Math.abs(val).toFixed(2).padStart(6, '0');
}

/**
 * Digital Readout (DRO) Telemetry Card.
 * Subscribes directly to `telemetryBus` and updates DOM refs at 10Hz with ZERO React re-renders.
 */
export const DroTelemetryCard: React.FC = () => {
  const pen = useMachineStore((s) => s.pen);

  const wxRef = useRef<HTMLSpanElement>(null);
  const wyRef = useRef<HTMLSpanElement>(null);
  const mxRef = useRef<HTMLSpanElement>(null);
  const myRef = useRef<HTMLSpanElement>(null);
  const wzRef = useRef<HTMLSpanElement>(null);
  const feedRef = useRef<HTMLSpanElement>(null);
  const plannerBarRef = useRef<HTMLDivElement>(null);
  const plannerTxtRef = useRef<HTMLSpanElement>(null);
  const rxBarRef = useRef<HTMLDivElement>(null);
  const rxTxtRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const unsub = telemetryBus.subscribeStatus((st) => {
      if (wxRef.current) wxRef.current.textContent = padCoord(st.wpos.x);
      if (wyRef.current) wyRef.current.textContent = padCoord(st.wpos.y);
      if (mxRef.current) mxRef.current.textContent = `机械 ${padCoord(st.mpos.x)}`;
      if (myRef.current) myRef.current.textContent = `机械 ${padCoord(st.mpos.y)}`;
      if (wzRef.current) wzRef.current.textContent = `Z ${st.wpos.z.toFixed(2)} mm`;
      if (feedRef.current) feedRef.current.textContent = `${Math.round(st.feed)} mm/min`;

      const plannerPct = Math.max(0, Math.min(100, (st.buf.planner / 15) * 100));
      if (plannerBarRef.current) {
        plannerBarRef.current.style.transform = `translateX(${plannerPct - 100}%)`;
        plannerBarRef.current.style.background =
          plannerPct < 25 ? 'var(--state-warn)' : 'var(--state-ready)';
      }
      if (plannerTxtRef.current) plannerTxtRef.current.textContent = `${st.buf.planner}/15`;

      const rxMax = st.buf.rx > 128 ? 512 : 128;
      const rxPct = Math.max(0, Math.min(100, (st.buf.rx / rxMax) * 100));
      if (rxBarRef.current) {
        rxBarRef.current.style.transform = `translateX(${rxPct - 100}%)`;
        rxBarRef.current.style.background =
          rxPct < 25 ? 'var(--state-warn)' : 'var(--accent-primary)';
      }
      if (rxTxtRef.current) rxTxtRef.current.textContent = `${st.buf.rx}B`;
    });
    return unsub;
  }, []);

  return (
    <div className="section-card">
      <div className="section-head">
        <span>位置</span>
        <span className={`pen-state ${pen === 'down' ? 'is-down' : ''}`}>
          {pen === 'down' ? '笔已落下' : '笔已抬起'}
        </span>
      </div>

      <div className="dro-grid mono">
        <div className="dro-axis">
          <span className="dro-lbl">X</span>
          <span className="dro-num" ref={wxRef}>
            000.00
          </span>
          <span className="dro-sub" ref={mxRef}>
            机械 000.00
          </span>
        </div>
        <div className="dro-axis">
          <span className="dro-lbl">Y</span>
          <span className="dro-num" ref={wyRef}>
            000.00
          </span>
          <span className="dro-sub" ref={myRef}>
            机械 000.00
          </span>
        </div>
      </div>

      <div className="row-between dro-aux mono">
        <span ref={wzRef}>Z 0.00 mm</span>
        <span ref={feedRef}>
          0 mm/min
        </span>
      </div>

      <div className="buf-row mono">
        <span title="写字机内部还能排队的动作数">动作队列</span>
        <div className="bar-track">
          <div
            ref={plannerBarRef}
            className="bar-fill is-live"
            style={{ background: 'var(--state-ready)' }}
          />
        </div>
        <span ref={plannerTxtRef} style={{ textAlign: 'right' }}>
          15/15
        </span>
      </div>

      <div className="buf-row mono">
        <span title="串口接收缓冲剩余空间">串口缓冲</span>
        <div className="bar-track">
          <div
            ref={rxBarRef}
            className="bar-fill is-live"
            style={{ background: 'var(--accent-primary)' }}
          />
        </div>
        <span ref={rxTxtRef} style={{ textAlign: 'right' }}>
          128B
        </span>
      </div>
    </div>
  );
};
