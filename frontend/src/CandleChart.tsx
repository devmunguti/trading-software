import { useEffect, useRef } from 'react'
import {
  CandlestickSeries,
  ColorType,
  createChart,
  createSeriesMarkers,
  LineStyle,
  type Time,
  type UTCTimestamp,
} from 'lightweight-charts'
import type { Candle, Setup, Snapshot, StorylineLifecycle } from './api'
import { brokerTimeToUtcSeconds } from './deskLogic'

type Props = {
  candles: Candle[]
  timeframe: string
  utcOffset: number
  snapshot: Snapshot
  storylines: StorylineLifecycle[]
  setups: Setup[]
}

function localTimeLabel(time: Time): string {
  if (typeof time === 'string') return time
  const date = typeof time === 'number'
    ? new Date(time * 1000)
    : new Date(Date.UTC(time.year, time.month - 1, time.day))
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
    .format(date)
}

export function CandleChart({ candles, timeframe, utcOffset, snapshot, storylines, setups }: Props) {
  const container = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const element = container.current
    if (!element) return

    const chart = createChart(element, {
      width: element.clientWidth,
      height: 360,
      layout: {
        background: { type: ColorType.Solid, color: '#ffffff' },
        textColor: '#62736a',
        fontFamily: 'Inter, Segoe UI, sans-serif',
      },
      grid: {
        vertLines: { color: '#f0f3f0' },
        horzLines: { color: '#f0f3f0' },
      },
      rightPriceScale: { borderColor: '#e1e8e2' },
      timeScale: { borderColor: '#e1e8e2', timeVisible: true, secondsVisible: false },
      localization: { timeFormatter: (time: Time) => localTimeLabel(time) },
    })
    const series = chart.addSeries(CandlestickSeries, {
      upColor: '#198253',
      downColor: '#bf4c51',
      borderUpColor: '#198253',
      borderDownColor: '#bf4c51',
      wickUpColor: '#198253',
      wickDownColor: '#bf4c51',
    })
    series.setData(candles.map((candle) => ({
      time: brokerTimeToUtcSeconds(candle.time, utcOffset) as UTCTimestamp,
      open: candle.open,
      high: candle.high,
      low: candle.low,
      close: candle.close,
    })))

    const active = storylines.find((item) => item.active)
    if (active) {
      const directionColor = active.direction === 'bullish' ? '#198253' : '#bf4c51'
      series.createPriceLine({
        price: active.starting_level,
        color: directionColor,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: `${active.timeframe} storyline start level`,
      })
      if (active.target_zone) {
        series.createPriceLine({
          price: active.target_zone.price,
          color: directionColor,
          lineWidth: 2,
          lineStyle: LineStyle.Dotted,
          axisLabelVisible: true,
          title: 'Estimated target zone',
        })
      }
      createSeriesMarkers(series, [{
        time: brokerTimeToUtcSeconds(active.start_t, utcOffset) as UTCTimestamp,
        position: active.direction === 'bullish' ? 'belowBar' : 'aboveBar',
        color: directionColor,
        shape: 'circle',
        text: `${active.timeframe} storyline start`,
      }])
    }

    for (const [levelTimeframe, levels] of Object.entries(snapshot.levels)) {
      for (const price of levels.resistance) {
        series.createPriceLine({
          price, color: '#a7b1ab', lineWidth: 1, lineStyle: LineStyle.Solid,
          axisLabelVisible: true, title: `${levelTimeframe} resistance`,
        })
      }
      for (const price of levels.support) {
        series.createPriceLine({
          price, color: '#a7b1ab', lineWidth: 1, lineStyle: LineStyle.Solid,
          axisLabelVisible: true, title: `${levelTimeframe} support`,
        })
      }
    }

    const latestSetup = setups[0]
    if (latestSetup) {
      for (const [title, price] of [
        ['Latest setup entry estimate', latestSetup.entry],
        ['Latest advisory stop', latestSetup.sl],
        ['Latest target estimate', latestSetup.tp],
      ] as const) {
        series.createPriceLine({
          price, color: '#65756d', lineWidth: 1, lineStyle: LineStyle.Dashed,
          axisLabelVisible: true, title,
        })
      }
    }

    chart.timeScale().fitContent()
    const resizeObserver = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width
      if (width) chart.applyOptions({ width })
    })
    resizeObserver.observe(element)

    return () => {
      resizeObserver.disconnect()
      chart.remove()
    }
  }, [candles, snapshot, setups, storylines, utcOffset])

  return (
    <div className="chart-frame">
      <div className="chart-heading">
        <strong>{timeframe} completed candles</strong>
        <span>Chart times converted using the feed's reported broker UTC offset.</span>
      </div>
      <div ref={container} className="candle-chart" role="img"
        aria-label={`${timeframe} candle chart with storyline, level, and setup overlays`} />
      <p className="chart-note">Historical broker DST changes are not available in the feed; older timestamps may be offset by one hour.</p>
    </div>
  )
}
