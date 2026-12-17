import React from 'react'


export const DescriptionView = React.lazy(() => import('./description').then(module => ({ default: module.Description })))

export function Description(props) { return <React.Suspense fallback={null}><DescriptionView {...props} /></React.Suspense> }

export const Assistant = React.lazy(() => import('./assistant').then(module => ({ default: module.Assistant })))

export const Roster = React.lazy(() => import('./roster').then(module => ({ default: module.Roster })))

export const WbsCalendar = React.lazy(() => import('./calendar').then(module => ({ default: module.WbsCalendar })))

export const Documents = React.lazy(() => import('./documents').then(module => ({ default: module.Documents })))

export const TaskDocuments = React.lazy(() => import('./task-documents').then(module => ({ default: module.TaskDocuments })))


// Dialogs and settings screens that are not part of the first screen load on first use.
function deferred(load, name) {
  const Lazy = React.lazy(() => load().then(module => ({ default: module[name] })))
  function Deferred(props) { return <React.Suspense fallback={null}><Lazy {...props} /></React.Suspense> }
  Deferred.displayName = name
  return Deferred
}

export const CreationSettings = deferred(() => import('./admin-settings'), 'CreationSettings')
export const MemberSettings = deferred(() => import('./member-settings'), 'MemberSettings')
export const ProjectLifecycle = deferred(() => import('./project-lifecycle'), 'ProjectLifecycle')
export const RecurringDialog = deferred(() => import('./recurring'), 'RecurringDialog')
export const BulkDialog = deferred(() => import('./bulk'), 'BulkDialog')
export const TokenDialog = deferred(() => import('./account'), 'TokenDialog')
export const TwoStepDialog = deferred(() => import('./two-step'), 'TwoStepDialog')
export const SystemStatusDialog = deferred(() => import('./system-status'), 'SystemStatusDialog')
export const ExternalNotificationSettings = deferred(() => import('./external-notifications'), 'ExternalNotificationSettings')
