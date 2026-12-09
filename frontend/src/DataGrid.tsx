import { createColumnHelper, tableFeatures, useTable } from '@tanstack/react-table'
import { useVirtualizer } from '@tanstack/react-virtual'
import { useMemo, useRef } from 'react'

import type { ColumnOut, ProfileOut, ResultOut } from './api.ts'

type Row = unknown[]

const features = tableFeatures({})
const helper = createColumnHelper<typeof features, Row>()
const ROW_HEIGHT = 26
const NUMBER_TYPES = new Set(['integer', 'decimal', 'double'])

/** The preview rows of a step output, with a profile of each column in its header. */
export function DataGrid({ result }: { result: ResultOut }) {
  const columns = useMemo(() => {
    const profiles = new Map(result.profile.map((p) => [p.column, p]))
    return helper.columns(
      result.columns.map((column, i) =>
        helper.accessor((row: Row) => row[i], {
          id: `c${i}`,
          header: () => <ColumnHeader column={column} profile={profiles.get(column.name)} />,
          cell: (info) => <Cell value={info.getValue()} type={column.type} />,
        }),
      ),
    )
  }, [result.columns, result.profile])
  const table = useTable({ features, columns, data: result.rows })
  const rows = table.getRowModel().rows

  const scroller = useRef<HTMLDivElement>(null)
  // We don't use the React Compiler, and the virtualizer stays inside this component.
  // oxlint-disable-next-line react/incompatible-library
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scroller.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 12,
    initialRect: { width: 800, height: 400 },
  })
  const items = virtualizer.getVirtualItems()
  const padTop = items[0]?.start ?? 0
  const padBottom = virtualizer.getTotalSize() - (items.at(-1)?.end ?? 0)

  return (
    <div className="grid-scroll" ref={scroller}>
      <table className="grid">
        <thead>
          {table.getHeaderGroups().map((group) => (
            <tr key={group.id}>
              <th className="rownum">#</th>
              {group.headers.map((header) => (
                <th key={header.id}>
                  <table.FlexRender header={header} />
                </th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody>
          {padTop > 0 && <tr aria-hidden style={{ height: padTop }} />}
          {items.map((item) => {
            const row = rows[item.index]
            return (
              <tr key={row.id} style={{ height: ROW_HEIGHT }}>
                <td className="rownum">{item.index + 1}</td>
                {row.getAllCells().map((cell) => (
                  <td key={cell.id}>
                    <table.FlexRender cell={cell} />
                  </td>
                ))}
              </tr>
            )
          })}
          {padBottom > 0 && <tr aria-hidden style={{ height: padBottom }} />}
        </tbody>
      </table>
      {rows.length === 0 && <p className="muted grid-empty">No rows.</p>}
    </div>
  )
}

function ColumnHeader({ column, profile }: { column: ColumnOut; profile?: ProfileOut }) {
  const range =
    profile && profile.min !== null && profile.max !== null
      ? `${show(profile.min)} … ${show(profile.max)}`
      : null
  return (
    <div className="col-head" title={range ? `${column.name}: ${range}` : column.name}>
      <span className="col-name">{column.name}</span>
      <span className="col-type">{column.type}</span>
      {profile && (
        <span className="col-profile">
          {profile.distinct.toLocaleString()} distinct
          {profile.empty > 0 && (
            <span className="col-empty"> · {profile.empty.toLocaleString()} empty</span>
          )}
        </span>
      )}
      {range && <span className="col-profile col-range">{range}</span>}
    </div>
  )
}

function Cell({ value, type }: { value: unknown; type: string }) {
  if (value === null || value === undefined) return <span className="cell-null">empty</span>
  return <span className={NUMBER_TYPES.has(type) ? 'cell-num' : undefined}>{show(value)}</span>
}

function show(value: unknown): string {
  if (typeof value === 'object' && value !== null) return JSON.stringify(value)
  return String(value)
}
