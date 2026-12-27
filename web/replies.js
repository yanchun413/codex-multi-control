'use strict'
// Keep AI output separate from user drafts, attachment controls and the app's own HTML.
const replyHTML=(()=>{
  const mobile=!['127.0.0.1','localhost'].includes(location.hostname)
  const md=window.markdownit({html:false,breaks:true,linkify:false,typographer:false})
  const escape=md.utils.escapeHtml
  const rules=md.renderer.rules
  const preview=/^http:\/\/127\.0\.0\.1:7410\/api\/tools\/005\/documents\/\d+\/versions\/\d+\/preview$/
  // A Chinese phrase can abut punctuation on both sides of a strong marker,
  // e.g. 请看**《示例》**和**提示：**正文. Adjust only tokenized delimiter
  // pairs. Escapes, literal stars in code, and multiplication stay untouched.
  md.inline.ruler2.before('balance_pairs','cn_strong',state=>{
    function adjust(list){
      let pending=false
      for(let i=0;i+1<list.length;i++){
        const a=list[i],b=list[i+1]
        if(a.marker!==42||a.length!==2||b.marker!==42||b.token!==a.token+1)continue
        const left=state.tokens[a.token-1],right=state.tokens[b.token+1]
        const before=left?.type==='text'?left.content:''
        const after=right?.type==='text'?right.content:''
        const cjk=/[\u3400-\u9fff\u3000-\u303f\uff01-\uff60]/
        const l=before.slice(-1),r=after[0]||''
        if(cjk.test(l)||cjk.test(r)||cjk.test(before.slice(-2))){
          if(!pending&&/[\p{L}\p{N}]/u.test(l)&&/^[“‘《【（「『〈"(]/u.test(r)){
            a.open=b.open=true;a.close=b.close=false
          }else if(pending&&/[\p{P}\p{S}]/u.test(l)&&/[\p{L}\p{N}]/u.test(r)){
            a.close=b.close=true;a.open=b.open=false
          }
        }
        if(!pending&&/^ +[\u3400-\u9fff]/.test(after))a.open=b.open=true
        if(pending&&/[\u3400-\u9fff] +$/.test(before))a.close=b.close=true
        if(pending&&a.close)pending=false
        else if(a.open)pending=true
        i++
      }
    }
    adjust(state.delimiters)
    for(const meta of state.tokens_meta)if(meta?.delimiters)adjust(meta.delimiters)
  })

  // A task excerpt may end halfway through bold text. Only hide the
  // unmatched opening marker in the last inline block of a cut-off reply.
  md.core.ruler.after('inline','short_reply',state=>{
    if(!state.env.truncated)return
    for(let i=state.tokens.length-1;i>=0;i--){
      const block=state.tokens[i]
      if(block.nesting===-1)continue
      if(block.type!=='inline')return
      const stars=[]
      for(const token of block.children){
        if(token.type!=='text')continue
        for(const m of token.content.matchAll(/(^|[^*])\*\*(?=[^*\s]|$)/g)){
          stars.push([token,m.index+m[1].length])
        }
      }
      if(stars.length===1){
        const [token,pos]=stars[0]
        token.content=token.content.slice(0,pos)+token.content.slice(pos+2)
      }
      return
    }
  })

  // Only the existing local document preview may open a browser tab.
  // Model-supplied URLs stay selectable text. Images use the attachment channel.
  rules.link_open=(tokens,i,options,env)=>{
    const href=tokens[i].attrGet('href')||''
    env.link=href
    if(preview.test(href)&&!mobile)return '<a target="_blank" rel="noopener noreferrer" href="'+escape(href)+'">'
    return '<span class="ref">'
  }
  rules.link_close=(tokens,i,options,env)=>{
    const href=env.link
    if(preview.test(href))return mobile?'</span>（电脑端预览）':'</a>'
    const address=md.normalizeLinkText(href)
    const label=tokens[i-1]?.content
    return '</span>'+(!address||label===address||label===href?'':'（'+escape(address)+'）')
  }
  rules.image=(tokens,i,options,env,self)=>{
    const label=self.renderInlineAsText(tokens[i].children,options,env)
    const url=tokens[i].attrGet('src')||''
    return escape(label||'图片')+(/^https?:\/\//i.test(url)?'（'+escape(md.normalizeLinkText(url))+'）':'')
  }
  rules.table_open=()=>'<div class="tableScroll" tabindex="0" role="region" aria-label="表格"><table>'
  rules.table_close=()=>'</table></div>\n'
  // WebView forbids inline styles. Use fixed classes for the alignment tokens.
  rules.th_open=rules.td_open=(tokens,i)=>{
    const cell=tokens[i],align=cell.attrGet('style')
    const cls=align==='text-align:right'?'num':align==='text-align:center'?'centered':''
    return '<'+cell.tag+(cls?' class="'+cls+'"':'')+'>'
  }

  // Reuse only the current conversation's rendered replies during status polls.
  const cache=new Map()
  function render(text,truncated=false){
    text=String(text??'')
    if(!truncated&&cache.has(text))return cache.get(text)
    let html
    try{
      html=md.render(text,{truncated})
    }catch{
      html='<div class="plainReply">'+escape(text)+'</div>'
    }
    if(!truncated)cache.set(text,html)
    return html
  }
  render.retain=rows=>{
    const visible=new Set(rows.filter(m=>m.role==='assistant'&&!m.truncated).map(m=>m.text))
    for(const text of cache.keys())if(!visible.has(text))cache.delete(text)
  }
  return render
})()
