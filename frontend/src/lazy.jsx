import React from 'react'


export const DescriptionView = React.lazy(() => import('./description').then(module => ({ default: module.Description })))

export function Description(props) { return <React.Suspense fallback={null}><DescriptionView {...props} /></React.Suspense> }

export const Assistant = React.lazy(() => import('./assistant').then(module => ({ default: module.Assistant })))

export const Roster = React.lazy(() => import('./roster').then(module => ({ default: module.Roster })))

export const WbsCalendar = React.lazy(() => import('./calendar').then(module => ({ default: module.WbsCalendar })))

export const Documents = React.lazy(() => import('./documents').then(module => ({ default: module.Documents })))

export const TaskDocuments = React.lazy(() => import('./documents').then(module => ({ default: module.TaskDocuments })))
