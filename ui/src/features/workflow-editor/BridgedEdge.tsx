import { createContext, useContext, useLayoutEffect, useMemo, useState, useSyncExternalStore, type JSX, type ReactNode } from 'react'
import { BaseEdge, getSmoothStepPath, Position, SmoothStepEdge, type SmoothStepEdgeProps } from '@xyflow/react'
// @ts-expect-error Node's native TypeScript loader needs the explicit extension.
import { saved_edge_points } from './handle_geometry.ts'
// @ts-expect-error Node's native TypeScript loader needs the explicit extension.
import { bridge_path, create_bridge_registry, other_segments, vertical_segments, type BridgeRegistry } from './edge_bridges.ts'

const bridge_registry_context = createContext<BridgeRegistry | null>(null)
const empty_snapshot: ReadonlyMap<string, readonly []> = new Map()
const read_empty_snapshot = () => empty_snapshot
const no_op_subscribe = () => () => {}

type BridgedEdgeData = { data?: { decoration_link?: unknown } }

export function EdgeBridgeProvider({ children }: { children: ReactNode }): JSX.Element {
  const [registry] = useState(create_bridge_registry)
  return <bridge_registry_context.Provider value={registry}>{children}</bridge_registry_context.Provider>
}

export function BridgedEdge(props: SmoothStepEdgeProps): JSX.Element {
  if ((props as SmoothStepEdgeProps & BridgedEdgeData).data?.decoration_link === true) {
    return <SmoothStepEdge {...props} />
  }
  return <RegisteredBridgedEdge {...props} />
}

function RegisteredBridgedEdge(props: SmoothStepEdgeProps): JSX.Element {
  const registry = useContext(bridge_registry_context)
  const id = props.id ?? ''
  const points = saved_edge_points(
    { x: props.sourceX, y: props.sourceY },
    { x: props.targetX, y: props.targetY },
  )
  if (props.sourcePosition === Position.Right) points.source = { x: props.sourceX + 5, y: props.sourceY }

  const [path, labelX, labelY] = getSmoothStepPath({
    sourceX: points.source.x,
    sourceY: points.source.y,
    sourcePosition: props.sourcePosition,
    targetX: points.target.x,
    targetY: points.target.y,
    targetPosition: props.targetPosition,
    borderRadius: props.pathOptions?.borderRadius,
    offset: props.pathOptions?.offset,
    stepPosition: props.pathOptions?.stepPosition,
  })
  const segments = useMemo(() => vertical_segments(path), [path])
  const snapshot = useSyncExternalStore(
    registry?.subscribe ?? no_op_subscribe,
    registry?.snapshot ?? read_empty_snapshot,
    registry?.snapshot ?? read_empty_snapshot,
  )
  useLayoutEffect(() => {
    if (registry && props.id) registry.set(props.id, segments)
  }, [registry, props.id, segments])
  useLayoutEffect(() => {
    if (!registry || !props.id) return
    return () => registry.remove(props.id!)
  }, [registry, props.id])
  const rendered_path = useMemo(
    () => registry ? bridge_path(path, other_segments(snapshot, id)) : path,
    [registry, path, snapshot, id],
  )

  return (
    <BaseEdge
      id={props.id}
      path={rendered_path}
      label={props.label}
      labelX={labelX}
      labelY={labelY}
      labelStyle={props.labelStyle}
      labelShowBg={props.labelShowBg}
      labelBgStyle={props.labelBgStyle}
      labelBgPadding={props.labelBgPadding}
      labelBgBorderRadius={props.labelBgBorderRadius}
      style={props.style}
      markerEnd={props.markerEnd}
      markerStart={props.markerStart}
      interactionWidth={props.interactionWidth}
    />
  )
}
