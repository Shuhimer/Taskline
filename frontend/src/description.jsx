import React, { memo } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

const plugins = [remarkGfm]
const fullComponents = {
  img: ({src, alt}) => src ? <img src={src} alt={alt || ''} loading="lazy" referrerPolicy="no-referrer"/> : alt,
}

// Keep card previews inside their existing navigation target. Block contents remain
// readable and inline formatting survives, without nesting links or controls in a button.
const inlineBlock = ({children}) => <>{children}{' '}</>
const previewComponents = {
  p: inlineBlock, li: inlineBlock, td: inlineBlock, th: inlineBlock,
  img: ({alt}) => alt || '',
}
const previewElements = ['p','li','td','th','img','strong','em','del','code','br']

export const Description = memo(function Description({children, preview = false, className = ''}) {
  const Container = preview ? 'span' : 'div'
  return <Container className={'description-markdown ' + className}>
    <Markdown remarkPlugins={plugins} skipHtml allowedElements={preview ? previewElements : undefined}
      unwrapDisallowed={preview} components={preview ? previewComponents : fullComponents}>{children}</Markdown>
  </Container>
})
