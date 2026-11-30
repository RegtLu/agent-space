using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Media;

namespace ANetDesktop {
 public sealed partial class Workbench {
  static readonly FontFamily MonoFont=new FontFamily("Cascadia Mono, Consolas, Microsoft YaHei UI");
  static readonly FontFamily MathFont=new FontFamily("Cambria Math, Segoe UI Symbol, Times New Roman, Microsoft YaHei UI");

  static readonly Dictionary<string,string> TexSymbols=BuildTexSymbols();
  static readonly HashSet<string> TexBigOps=new HashSet<string>(new[]{"sum","prod","coprod","bigcup","bigcap","bigoplus","bigotimes","lim","limsup","liminf","max","min","sup","inf","argmax","argmin"});
  static readonly HashSet<string> TexFuncs=new HashSet<string>(new[]{"sin","cos","tan","cot","sec","csc","arcsin","arccos","arctan","sinh","cosh","tanh","log","ln","lg","exp","det","dim","ker","rank","tr","gcd","Pr"});

  static Dictionary<string,string> BuildTexSymbols(){
   var d=new Dictionary<string,string>();
   string[] pairs=new[]{
    "alpha","α","beta","β","gamma","γ","delta","δ","epsilon","ϵ","varepsilon","ε","zeta","ζ","eta","η","theta","θ","vartheta","ϑ",
    "iota","ι","kappa","κ","lambda","λ","mu","μ","nu","ν","xi","ξ","pi","π","rho","ρ","sigma","σ","varsigma","ς","tau","τ",
    "upsilon","υ","phi","ϕ","varphi","φ","chi","χ","psi","ψ","omega","ω",
    "Gamma","Γ","Delta","Δ","Theta","Θ","Lambda","Λ","Xi","Ξ","Pi","Π","Sigma","Σ","Upsilon","Υ","Phi","Φ","Psi","Ψ","Omega","Ω",
    "pm","±","mp","∓","times","×","div","÷","cdot","⋅","ast","∗","star","⋆","circ","∘","bullet","∙","oplus","⊕","ominus","⊖","otimes","⊗",
    "leq","≤","le","≤","geq","≥","ge","≥","neq","≠","ne","≠","approx","≈","equiv","≡","sim","∼","simeq","≃","cong","≅","propto","∝","ll","≪","gg","gg",
    "in","∈","notin","∉","ni","∋","subset","⊂","subseteq","⊆","supset","⊃","supseteq","⊇","cup","∪","cap","∩","setminus","∖","emptyset","∅","varnothing","∅",
    "forall","∀","exists","∃","neg","¬","lnot","¬","land","∧","wedge","∧","lor","∨","vee","∨","top","⊤","bot","⊥","perp","⊥","parallel","∥","angle","∠",
    "to","→","rightarrow","→","leftarrow","←","leftrightarrow","↔","Rightarrow","⇒","Leftarrow","⇐","Leftrightarrow","⇔","iff","⇔","implies","⟹","mapsto","↦","uparrow","↑","downarrow","↓",
    "infty","∞","partial","∂","nabla","∇","hbar","ℏ","ell","ℓ","Re","ℜ","Im","ℑ",
    "dots","…","ldots","…","cdots","⋯","vdots","⋮","ddots","⋱","prime","′","degree","°","checkmark","✓",
    "sum","∑","prod","∏","coprod","∐","int","∫","iint","∬","iiint","∭","oint","∮","bigcup","⋃","bigcap","⋂","bigoplus","⊕","bigotimes","⊗",
    "lim","lim","limsup","lim sup","liminf","lim inf","max","max","min","min","sup","sup","inf","inf","argmax","arg max","argmin","arg min"
   };
   for(int i=0;i+1<pairs.Length;i+=2)d[pairs[i]]=pairs[i+1];
   d["gg"]="≫";
   return d;
  }

  internal static string CleanStepDetail(string raw){
   if(String.IsNullOrEmpty(raw))return "";
   string s=Regex.Replace(raw,@"\*\*([^*\r\n]+)\*\*","$1");
   s=Regex.Replace(s,@"^`([^`\r\n]+)`$","$1");
   return s.Trim();
  }

  // ---- Native 2D LaTeX Math Layout for WPF ----
  sealed class TexParser {
   readonly string s;
   int i;
   readonly double size;
   readonly bool display;
   public TexParser(string src,double fontSize,bool disp){s=src??"";i=0;size=fontSize;display=disp;}
   void SkipWs(){while(i<s.Length&&Char.IsWhiteSpace(s[i]))i++;}
   string ReadGroup(){
    SkipWs();
    if(i>=s.Length)return "";
    if(s[i]=='{'){
     i++;int depth=1,start=i;
     while(i<s.Length&&depth>0){
      if(s[i]=='\\'){i+=2;continue;}
      if(s[i]=='{')depth++;else if(s[i]=='}')depth--;
      if(depth>0)i++;
     }
     string res=s.Substring(start,Math.Max(0,Math.Min(i,s.Length)-start));
     if(i<s.Length&&s[i]=='}')i++;
     return res;
    }
    if(s[i]=='\\'){
     int start=i;i++;
     if(i<s.Length&&Char.IsLetter(s[i])){while(i<s.Length&&Char.IsLetter(s[i]))i++;}
     else if(i<s.Length)i++;
     return s.Substring(start,i-start);
    }
    return s[i++].ToString();
   }
   string ReadBracket(){
    SkipWs();
    if(i>=s.Length||s[i]!='[')return null;
    i++;int depth=1,start=i;
    while(i<s.Length&&depth>0){
     if(s[i]=='\\'){i+=2;continue;}
     if(s[i]=='[')depth++;else if(s[i]==']')depth--;
     if(depth>0)i++;
    }
    string res=s.Substring(start,Math.Max(0,Math.Min(i,s.Length)-start));
    if(i<s.Length&&s[i]==']')i++;
    return res;
   }
   TextBlock Sym(string txt,double fs,bool italic,bool bold){
    return new TextBlock{
     Text=txt,FontFamily=MathFont,FontSize=fs,
     FontStyle=italic?FontStyles.Italic:FontStyles.Normal,
     FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,
     Foreground=Solid(ParseHex("#F8FAFC")),
     TextWrapping=TextWrapping.NoWrap,
     VerticalAlignment=VerticalAlignment.Center,
     Margin=new Thickness(0.5,0,0.5,0)
    };
   }
   FrameworkElement ParseSub(string sub,double fs,bool disp){
    return new TexParser(sub,fs,disp).ParseRow();
   }
   FrameworkElement ReadAtom(out bool stackLimits){
    stackLimits=false;
    SkipWs();
    if(i>=s.Length)return null;
    char ch=s[i];
    if(ch=='{')return ParseSub(ReadGroup(),size,display);
    if(ch=='}'){i++;return null;}
    if(ch=='\\'){
     i++;
     if(i>=s.Length)return null;
     if(!Char.IsLetter(s[i])){
      char c=s[i++];
      if(c==','||c==';'||c==':'||c==' ')return new Border{Width=c==','?3:5};
      if(c=='!')return new Border{Width=0};
      return Sym(c.ToString(),size,false,false);
     }
     int start=i;while(i<s.Length&&Char.IsLetter(s[i]))i++;
     string cmd=s.Substring(start,i-start);
     if(cmd=="left"||cmd=="right"){
      SkipWs();
      if(i>=s.Length)return null;
      string d=s[i++].ToString();
      if(d=="\\"){
       int ds=i;while(i<s.Length&&Char.IsLetter(s[i]))i++;
       string sub=ds<i?s.Substring(ds,i-ds):(i<s.Length?s[i++].ToString():"");
       d=sub=="langle"?"⟨":sub=="rangle"?"⟩":sub=="lVert"||sub=="rVert"?"‖":TexSymbols.ContainsKey(sub)?TexSymbols[sub]:sub;
      }
      if(d==".")return new Border{Width=0};
      return Sym(d,size*1.12,false,false);
     }
     if(cmd=="frac"||cmd=="dfrac"||cmd=="tfrac"){
      double fs=Math.Max(9.5,size*(cmd=="dfrac"?0.92:0.84));
      var num=ParseSub(ReadGroup(),fs,false);
      var den=ParseSub(ReadGroup(),fs,false);
      num.HorizontalAlignment=HorizontalAlignment.Center;
      den.HorizontalAlignment=HorizontalAlignment.Center;
      var sp=new StackPanel{VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(3,1,3,1)};
      sp.Children.Add(num);
      sp.Children.Add(new Border{Height=1.1,Background=Solid(ParseHex("#CBD5E1")),Margin=new Thickness(1,1.5,1,1.5)});
      sp.Children.Add(den);
      return sp;
     }
     if(cmd=="sqrt"){
      string deg=ReadBracket();
      var rad=ParseSub(ReadGroup(),size*0.95,false);
      var row=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(1,1,2,1)};
      if(!String.IsNullOrEmpty(deg)){
       var degEl=ParseSub(deg,Math.Max(8.5,size*0.65),false);
       degEl.VerticalAlignment=VerticalAlignment.Top;
       degEl.Margin=new Thickness(0,0,-2,0);
       row.Children.Add(degEl);
      }
      row.Children.Add(new TextBlock{Text="√",FontFamily=MathFont,FontSize=size*1.14,Foreground=Solid(ParseHex("#E2E8F0")),VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(0,0,0,0)});
      row.Children.Add(new Border{BorderBrush=Solid(ParseHex("#CBD5E1")),BorderThickness=new Thickness(0,1.1,0,0),Padding=new Thickness(2,1,2,0),Child=rad,VerticalAlignment=VerticalAlignment.Center});
      return row;
     }
     if(cmd=="text"||cmd=="textrm"||cmd=="textbf"||cmd=="textit"||cmd=="mathrm"||cmd=="mathbf"||cmd=="operatorname"){
      string txt=ReadGroup();
      return new TextBlock{
       Text=txt,FontSize=size*0.95,
       FontWeight=(cmd=="textbf"||cmd=="mathbf")?FontWeights.SemiBold:FontWeights.Normal,
       FontStyle=cmd=="textit"?FontStyles.Italic:FontStyles.Normal,
       Foreground=Solid(ParseHex("#F1F5F9")),TextWrapping=TextWrapping.NoWrap,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(1,0,1,0)
      };
     }
     if(cmd=="mathbb"){
      string b=ReadGroup().Trim();
      string sym=b=="R"?"ℝ":b=="Z"?"ℤ":b=="N"?"ℕ":b=="Q"?"ℚ":b=="C"?"ℂ":b=="E"?"𝔼":b=="P"?"ℙ":b;
      return Sym(sym,size,false,true);
     }
     if(cmd=="hat"||cmd=="widehat"||cmd=="bar"||cmd=="overline"||cmd=="vec"||cmd=="overrightarrow"||cmd=="tilde"||cmd=="widetilde"||cmd=="dot"){
      var inner=ParseSub(ReadGroup(),size,false);
      if(cmd=="bar"||cmd=="overline"){
       return new Border{BorderBrush=Solid(ParseHex("#E2E8F0")),BorderThickness=new Thickness(0,1.1,0,0),Padding=new Thickness(1,1,1,0),Child=inner,VerticalAlignment=VerticalAlignment.Center};
      }
      string acc=(cmd=="hat"||cmd=="widehat")?"^":(cmd=="vec"||cmd=="overrightarrow")?"→":(cmd=="dot"?"˙":"~");
      var sp=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
      sp.Children.Add(new TextBlock{Text=acc,FontSize=size*0.72,Foreground=Solid(ParseHex("#E2E8F0")),HorizontalAlignment=HorizontalAlignment.Center,Margin=new Thickness(0,0,0,-4),TextWrapping=TextWrapping.NoWrap});
      inner.HorizontalAlignment=HorizontalAlignment.Center;
      sp.Children.Add(inner);
      return sp;
     }
     if(cmd=="begin"){
      string env=ReadGroup().Trim();
      string endTag="\\end{"+env+"}";
      int endIdx=s.IndexOf(endTag,i,StringComparison.Ordinal);
      string body=endIdx>=0?s.Substring(i,endIdx-i):s.Substring(i);
      i=endIdx>=0?endIdx+endTag.Length:s.Length;
      string[] rawRows=body.Split(new[]{"\\\\"},StringSplitOptions.RemoveEmptyEntries);
      var grid=new Grid{VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(2,1,2,1)};
      int maxCols=1;
      var parsedCells=new List<string[]>();
      for(int r=0;r<rawRows.Length;r++){
       string rt=rawRows[r].Trim();if(rt=="")continue;
       string[] cols=rt.Split('&');
       if(cols.Length>maxCols)maxCols=cols.Length;
       parsedCells.Add(cols);
      }
      for(int c=0;c<maxCols;c++)grid.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
      for(int r=0;r<parsedCells.Count;r++){
       grid.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
       for(int c=0;c<parsedCells[r].Length;c++){
        var cell=ParseSub(parsedCells[r][c].Trim(),size*0.9,false);
        cell.Margin=new Thickness(4,1,4,1);
        cell.HorizontalAlignment=env=="cases"?HorizontalAlignment.Left:HorizontalAlignment.Center;
        Grid.SetRow(cell,r);Grid.SetColumn(cell,c);
        grid.Children.Add(cell);
       }
      }
      string lBr=env=="pmatrix"?"(":env=="bmatrix"?"[":env=="Bmatrix"||env=="cases"?"{":env=="vmatrix"?"|":"";
      string rBr=env=="pmatrix"?")":env=="bmatrix"?"]":env=="Bmatrix"?"}":env=="vmatrix"?"|":"";
      var wrap=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
      if(lBr!="")wrap.Children.Add(Sym(lBr,size*1.35,false,false));
      wrap.Children.Add(grid);
      if(rBr!="")wrap.Children.Add(Sym(rBr,size*1.35,false,false));
      return wrap;
     }
     if(cmd=="quad"||cmd=="qquad")return new Border{Width=cmd=="qquad"?18:10};
     if(TexBigOps.Contains(cmd)){
      stackLimits=display;
      string opTxt=TexSymbols.ContainsKey(cmd)?TexSymbols[cmd]:cmd;
      bool isSym=opTxt.Length==1&&!Char.IsLetter(opTxt[0]);
      return Sym(opTxt,isSym?size*(display?1.32:1.1):size*0.95,false,false);
     }
     if(TexFuncs.Contains(cmd))return Sym(cmd,size*0.95,false,false);
     if(TexSymbols.ContainsKey(cmd)){
      string v=TexSymbols[cmd];
      bool isGreek=v.Length==1&&v[0]>=0x03B1&&v[0]<=0x03C9;
      return Sym(v,size,isGreek,false);
     }
     return Sym(cmd,size,false,false);
    }
    if(Char.IsDigit(ch)){
     int start=i;while(i<s.Length&&(Char.IsDigit(s[i])||s[i]=='.'))i++;
     return Sym(s.Substring(start,i-start),size,false,false);
    }
    if(Char.IsLetter(ch)){i++;return Sym(ch.ToString(),size,true,false);}
    i++;
    if(ch=='-')return Sym("−",size,false,false);
    if(ch=='+'||ch=='='||ch=='<'||ch=='>')return new TextBlock{Text=ch.ToString(),FontFamily=MathFont,FontSize=size,Foreground=Solid(ParseHex("#CBD5E1")),TextWrapping=TextWrapping.NoWrap,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(3,0,3,0)};
    return Sym(ch.ToString(),size,false,false);
   }

   public FrameworkElement ParseRow(){
    var row=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
    while(i<s.Length){
     SkipWs();
     if(i>=s.Length)break;
     if(s[i]=='^'||s[i]=='_'){
      char op=s[i++];
      var sc=ParseSub(ReadGroup(),Math.Max(8.5,size*0.72),false);
      sc.VerticalAlignment=op=='^'?VerticalAlignment.Top:VerticalAlignment.Bottom;
      row.Children.Add(sc);
      continue;
     }
     bool stackLim;
     var atom=ReadAtom(out stackLim);
     if(atom==null)continue;
     string subStr=null,supStr=null;
     while(true){
      SkipWs();
      if(i<s.Length&&s[i]=='_'&&subStr==null){i++;subStr=ReadGroup();}
      else if(i<s.Length&&s[i]=='^'&&supStr==null){i++;supStr=ReadGroup();}
      else if(i<s.Length&&s[i]=='\''){
       var sb=new StringBuilder();while(i<s.Length&&s[i]=='\''){sb.Append("′");i++;}
       supStr=(supStr??"")+sb.ToString();
      }else break;
     }
     if(subStr==null&&supStr==null){row.Children.Add(atom);continue;}
     double sfs=Math.Max(8.5,size*0.72);
     var subEl=subStr!=null?ParseSub(subStr,sfs,false):null;
     var supEl=supStr!=null?ParseSub(supStr,sfs,false):null;
     if(stackLim){
      var col=new StackPanel{VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(2,0,2,0)};
      if(supEl!=null){supEl.HorizontalAlignment=HorizontalAlignment.Center;col.Children.Add(supEl);}
      atom.HorizontalAlignment=HorizontalAlignment.Center;col.Children.Add(atom);
      if(subEl!=null){subEl.HorizontalAlignment=HorizontalAlignment.Center;col.Children.Add(subEl);}
      row.Children.Add(col);
     }else{
      var pair=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
      pair.Children.Add(atom);
      var scripts=new StackPanel{VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(0.5,0,1.5,0)};
      if(supEl!=null){supEl.Margin=new Thickness(0,-3,0,subEl!=null?0:3);scripts.Children.Add(supEl);}
      if(subEl!=null){subEl.Margin=new Thickness(0,supEl!=null?0:4,0,-2);scripts.Children.Add(subEl);}
      pair.Children.Add(scripts);
      row.Children.Add(pair);
     }
    }
    return row;
   }
  }

  static FrameworkElement BuildMathVisual(string tex,double fontSize,bool display){
   return new TexParser((tex??"").Trim(),fontSize,display).ParseRow();
  }

  // ---- Rich Inline & Block Markdown Renderer for WPF ----
  static readonly Regex InlineTokenRe=new Regex(
   @"(`[^`\r\n]+`)|(\\\([^\r\n]+?\\\))|(\$(?!\s)[^\r\n$]{1,200}?(?<!\s)\$(?!\d))|(\[[^\]]+\]\(https?://[^\)\s]+\))|(\*\*\*[^*\r\n]+?\*\*\*)|(\*\*[^*\r\n]+?\*\*)|(__[^_\r\n]+?__)|(~~[^~\r\n]+?~~)|(\*[^*\s][^*\r\n]*?\*)",
   RegexOptions.Compiled);

  void AppendRichInlines(InlineCollection inlines,string line,Color fg,double fontSize){
   if(String.IsNullOrEmpty(line))return;
   string clean=line.Replace("\\$","\uE001");
   int pos=0;
   foreach(Match m in InlineTokenRe.Matches(clean)){
    if(m.Index>pos){
     inlines.Add(new Run(clean.Substring(pos,m.Index-pos).Replace("\uE001","$")){Foreground=Solid(fg)});
    }
    string tok=m.Value;
    if(m.Groups[1].Success){
     // Inline `code`
     string code=tok.Substring(1,tok.Length-2).Replace("\uE001","$");
     var badge=new Border{
      Background=Solid(ParseHex("#151F32")),BorderBrush=Solid(ParseHex("#2E3E5C")),BorderThickness=new Thickness(1),
      CornerRadius=new CornerRadius(4),Padding=new Thickness(5,0.5,5,1),Margin=new Thickness(1,0,1,-1),
      Child=new TextBlock{Text=code,FontFamily=MonoFont,FontSize=Math.Max(11,fontSize-1.2),Foreground=Solid(ParseHex("#FBD38D")),TextWrapping=TextWrapping.NoWrap}
     };
     inlines.Add(new InlineUIContainer(badge){BaselineAlignment=BaselineAlignment.Center});
    }else if(m.Groups[2].Success||m.Groups[3].Success){
     string expr=m.Groups[2].Success?tok.Substring(2,tok.Length-4):tok.Substring(1,tok.Length-2);
     expr=expr.Replace("\uE001","$");
     var mathEl=BuildMathVisual(expr,fontSize,false);
     var holder=new Border{Padding=new Thickness(2,0,2,0),Child=mathEl};
     inlines.Add(new InlineUIContainer(holder){BaselineAlignment=BaselineAlignment.Center});
    }else if(m.Groups[4].Success){
     int split=tok.IndexOf("](",StringComparison.Ordinal);
     string lbl=tok.Substring(1,split-1).Replace("\uE001","$");
     string url=tok.Substring(split+2,tok.Length-split-3);
     var hl=new Hyperlink(new Run(lbl)){Foreground=Solid(ParseHex("#60A5FA")),TextDecorations=TextDecorations.Underline};
     string capUrl=url;
     hl.Click+=(s,e)=>{try{if(capUrl.StartsWith("https://",StringComparison.OrdinalIgnoreCase)||capUrl.StartsWith("http://",StringComparison.OrdinalIgnoreCase))Process.Start(new ProcessStartInfo(capUrl){UseShellExecute=true});}catch{}};
     inlines.Add(hl);
    }else if(m.Groups[5].Success){
     inlines.Add(new Run(tok.Substring(3,tok.Length-6).Replace("\uE001","$")){FontWeight=FontWeights.Bold,FontStyle=FontStyles.Italic,Foreground=Solid(ParseHex("#FFFFFF"))});
    }else if(m.Groups[6].Success||m.Groups[7].Success){
     inlines.Add(new Run(tok.Substring(2,tok.Length-4).Replace("\uE001","$")){FontWeight=FontWeights.SemiBold,Foreground=Solid(ParseHex("#FFFFFF"))});
    }else if(m.Groups[8].Success){
     inlines.Add(new Run(tok.Substring(2,tok.Length-4).Replace("\uE001","$")){TextDecorations=TextDecorations.Strikethrough,Foreground=Solid(ParseHex("#94A3B8"))});
    }else if(m.Groups[9].Success){
     inlines.Add(new Run(tok.Substring(1,tok.Length-2).Replace("\uE001","$")){FontStyle=FontStyles.Italic,Foreground=Solid(ParseHex("#E2E8F0"))});
    }
    pos=m.Index+m.Length;
   }
   if(pos<clean.Length){
    inlines.Add(new Run(clean.Substring(pos).Replace("\uE001","$")){Foreground=Solid(fg)});
   }
  }

  FrameworkElement BuildRichTextBlock(string text,Color fg,double fontSize,double lineHeight){
   return BuildRichTextBlock(text,fg,fontSize,lineHeight,FontWeights.Normal);
  }
  // Read-only, borderless RichTextBox so chat prose can be selected and copied while keeping the TextBlock look.
  FrameworkElement BuildRichTextBlock(string text,Color fg,double fontSize,double lineHeight,FontWeight weight){
   var para=new Paragraph{Margin=new Thickness(0),LineHeight=lineHeight};
   string[] lines=(text??"").Split('\n');
   for(int i=0;i<lines.Length;i++){
    if(i>0)para.Inlines.Add(new LineBreak());
    AppendRichInlines(para.Inlines,lines[i],fg,fontSize);
   }
   var doc=new FlowDocument(para){PagePadding=new Thickness(0),FontSize=fontSize,FontWeight=weight,Foreground=Solid(fg),FontFamily=window.FontFamily,TextAlignment=TextAlignment.Left};
   var box=new RichTextBox{
    Document=doc,IsReadOnly=true,IsDocumentEnabled=true,IsTabStop=false,
    Background=Brushes.Transparent,BorderThickness=new Thickness(0),Padding=new Thickness(0),Margin=new Thickness(0),
    Foreground=Solid(fg),FontSize=fontSize,FontWeight=weight,
    VerticalScrollBarVisibility=ScrollBarVisibility.Disabled,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
    SelectionBrush=Solid(ParseHex("#8D442C")),CaretBrush=Brushes.Transparent,FocusVisualStyle=null,Cursor=Cursors.IBeam
   };
   BubbleMouseWheel(box);
   return box;
  }
  // Text controls swallow mouse-wheel events; forward them so the chat list keeps scrolling over message text.
  static void BubbleMouseWheel(UIElement element){
   element.PreviewMouseWheel+=(s,e)=>{
    if(e.Handled)return;
    var self=s as FrameworkElement;
    var parent=self==null?null:(self.Parent as UIElement??VisualTreeHelper.GetParent(self) as UIElement);
    if(parent==null)return;
    e.Handled=true;
    parent.RaiseEvent(new MouseWheelEventArgs(e.MouseDevice,e.Timestamp,e.Delta){RoutedEvent=UIElement.MouseWheelEvent,Source=s});
   };
  }

  FrameworkElement BuildCodeCard(string lang,string code){
   var card=new Border{
    Background=Solid(ParseHex("#070A11")),BorderBrush=Solid(ParseHex("#263348")),BorderThickness=new Thickness(1),
    CornerRadius=new CornerRadius(9),Margin=new Thickness(0,6,0,6),ClipToBounds=true
   };
   var sp=new StackPanel();
   var bar=new Grid{Background=Solid(ParseHex("#0E1524")),Margin=new Thickness(0)};
   bar.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1,GridUnitType.Star)});
   bar.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
   bar.Children.Add(new TextBlock{
    Text=String.IsNullOrEmpty(lang)?"代码":lang.ToLowerInvariant(),
    FontFamily=MonoFont,FontSize=11,Foreground=Solid(ParseHex("#7DD3FC")),
    VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(10,5,6,5)
   });
   var copyBtn=new Button{
    Content="复制代码",Padding=new Thickness(8,2,8,2),MinHeight=21,FontSize=10.5,
    Margin=new Thickness(0,3,8,3),Background=Solid(ParseHex("#182234")),BorderBrush=Solid(ParseHex("#30405A")),Foreground=Solid(ParseHex("#CBD5E1"))
   };
   string capCode=code;
   copyBtn.Click+=(s,e)=>{
    try{Clipboard.SetText(capCode);copyBtn.Content="已复制 ✓";Notice("已复制代码块内容。");}catch{}
   };
   Grid.SetColumn(copyBtn,1);
   bar.Children.Add(copyBtn);
   sp.Children.Add(bar);
   sp.Children.Add(new Border{Height=1,Background=Solid(ParseHex("#1E293B"))});
   var codeBox=new TextBox{
    Text=code,IsReadOnly=true,AcceptsReturn=true,TextWrapping=TextWrapping.NoWrap,
    HorizontalScrollBarVisibility=ScrollBarVisibility.Auto,VerticalScrollBarVisibility=ScrollBarVisibility.Disabled,
    FontFamily=MonoFont,FontSize=12.2,Foreground=Solid(ParseHex("#E2E8F0")),
    Background=Brushes.Transparent,BorderThickness=new Thickness(0),Padding=new Thickness(10,8,10,8),MinHeight=26
   };
   BubbleMouseWheel(codeBox);
   sp.Children.Add(codeBox);
   card.Child=sp;
   return card;
  }

  static bool IsTableDivider(string line){
   if(String.IsNullOrEmpty(line)||line.IndexOf('|')<0)return false;
   return Regex.IsMatch(line.Trim(),@"^\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?$");
  }
  static string[] SplitTableRow(string line){
   string t=line.Trim();
   if(t.StartsWith("|",StringComparison.Ordinal))t=t.Substring(1);
   if(t.EndsWith("|",StringComparison.Ordinal))t=t.Substring(0,t.Length-1);
   string[] parts=t.Split('|');
   for(int i=0;i<parts.Length;i++)parts[i]=parts[i].Trim();
   return parts;
  }

  internal FrameworkElement BuildRichMessageBody(string rawMarkdown,bool isSys){
   string src=(rawMarkdown??"").Replace("\r\n","\n").Replace("\r","\n");
   Color baseFg=ParseHex(isSys?"#CBD5E1":"#EEF2F8");
   var root=new StackPanel();

   // Tokenize fenced code blocks and display math $$...$$ / \[...\] first
   var blockRe=new Regex(@"```([A-Za-z0-9_+#.-]{0,24})[ \t]*\n([\s\S]*?)```|\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]",RegexOptions.Compiled);
   int cursor=0;
   var segments=new List<KeyValuePair<string,string[]>>();
   foreach(Match m in blockRe.Matches(src)){
    if(m.Index>cursor)segments.Add(new KeyValuePair<string,string[]>("prose",new[]{src.Substring(cursor,m.Index-cursor)}));
    if(m.Groups[2].Success){
     string code=m.Groups[2].Value;
     if(code.EndsWith("\n",StringComparison.Ordinal))code=code.Substring(0,code.Length-1);
     segments.Add(new KeyValuePair<string,string[]>("code",new[]{m.Groups[1].Value,code}));
    }else{
     string expr=(m.Groups[3].Success?m.Groups[3].Value:m.Groups[4].Value).Trim();
     segments.Add(new KeyValuePair<string,string[]>("math",new[]{expr}));
    }
    cursor=m.Index+m.Length;
   }
   if(cursor<src.Length)segments.Add(new KeyValuePair<string,string[]>("prose",new[]{src.Substring(cursor)}));

   for(int si=0;si<segments.Count;si++){
    string kind=segments[si].Key;
    if(kind=="code"){
     root.Children.Add(BuildCodeCard(segments[si].Value[0],segments[si].Value[1]));
     continue;
    }
    if(kind=="math"){
     var mathVisual=BuildMathVisual(segments[si].Value[0],14.2,true);
     mathVisual.HorizontalAlignment=HorizontalAlignment.Center;
     var mathBox=new Border{
      Background=Solid(ParseHex("#0B111E")),BorderBrush=Solid(ParseHex("#24324A")),BorderThickness=new Thickness(1),
      CornerRadius=new CornerRadius(9),Padding=new Thickness(12,9,12,9),Margin=new Thickness(0,6,0,6),
      Child=new ScrollViewer{HorizontalScrollBarVisibility=ScrollBarVisibility.Auto,VerticalScrollBarVisibility=ScrollBarVisibility.Disabled,Content=mathVisual}
     };
     root.Children.Add(mathBox);
     continue;
    }

    string[] lines=segments[si].Value[0].Split('\n');
    int idx=0;
    while(idx<lines.Length){
     string raw=lines[idx];
     string tr=raw.Trim();
     if(tr==""){idx++;continue;}
     if(Regex.IsMatch(tr,@"^(?:-{3,}|\*{3,}|_{3,})$")){
      root.Children.Add(new Border{Height=1,Background=Solid(ParseHex("#243044")),Margin=new Thickness(0,8,0,8)});
      idx++;continue;
     }
     var hm=Regex.Match(tr,@"^(#{1,4})\s+(.+)$");
     if(hm.Success){
      int lvl=hm.Groups[1].Value.Length;
      double hfs=lvl==1?16.2:(lvl==2?14.8:(lvl==3?13.8:13.2));
      var htb=BuildRichTextBlock(hm.Groups[2].Value.Trim(),ParseHex("#F8FAFC"),hfs,hfs+6,FontWeights.SemiBold);
      htb.Margin=new Thickness(0,root.Children.Count==0?0:8,0,4);
      root.Children.Add(htb);
      if(lvl==1)root.Children.Add(new Border{Height=1,Background=Solid(ParseHex("#222E42")),Margin=new Thickness(0,0,0,5)});
      idx++;continue;
     }
     // GFM Table
     if(tr.IndexOf('|')>=0&&idx+1<lines.Length&&IsTableDivider(lines[idx+1])){
      string[] headers=SplitTableRow(lines[idx]);
      idx+=2;
      var rows=new List<string[]>();
      while(idx<lines.Length&&lines[idx].Trim()!=""&&lines[idx].IndexOf('|')>=0){
       rows.Add(SplitTableRow(lines[idx]));idx++;
      }
      var tGrid=new Grid();
      for(int c=0;c<headers.Length;c++)tGrid.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1,GridUnitType.Star)});
      tGrid.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
      for(int c=0;c<headers.Length;c++){
       var hCell=new Border{
        Background=Solid(ParseHex("#152033")),BorderBrush=Solid(ParseHex("#26344B")),BorderThickness=new Thickness(0,0,c<headers.Length-1?1:0,1),
        Padding=new Thickness(8,5,8,5),
        Child=BuildRichTextBlock(headers[c],ParseHex("#F1F5F9"),12.0,17,FontWeights.SemiBold)
       };
       Grid.SetRow(hCell,0);Grid.SetColumn(hCell,c);tGrid.Children.Add(hCell);
      }
      for(int r=0;r<rows.Count;r++){
       tGrid.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
       for(int c=0;c<headers.Length;c++){
        string val=c<rows[r].Length?rows[r][c]:"";
        var dCell=new Border{
         Background=Solid(ParseHex(r%2==1?"#0C121F":"#090E18")),BorderBrush=Solid(ParseHex("#1F2B3E")),
         BorderThickness=new Thickness(0,0,c<headers.Length-1?1:0,r<rows.Count-1?1:0),
         Padding=new Thickness(8,5,8,5),
         Child=BuildRichTextBlock(val,baseFg,12.0,17)
        };
        Grid.SetRow(dCell,r+1);Grid.SetColumn(dCell,c);tGrid.Children.Add(dCell);
       }
      }
      root.Children.Add(new Border{
       BorderBrush=Solid(ParseHex("#28364E")),BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(8),
       Margin=new Thickness(0,6,0,6),ClipToBounds=true,Child=tGrid
      });
      continue;
     }
     // Blockquote
     if(tr.StartsWith(">",StringComparison.Ordinal)){
      var qLines=new List<string>();
      while(idx<lines.Length&&lines[idx].Trim().StartsWith(">",StringComparison.Ordinal)){
       string ql=lines[idx].Trim().Substring(1);
       if(ql.StartsWith(" ",StringComparison.Ordinal))ql=ql.Substring(1);
       qLines.Add(ql);idx++;
      }
      var qBox=new Border{
       Background=Solid(ParseHex("#0D1524")),BorderBrush=Solid(ParseHex("#38E8C6")),BorderThickness=new Thickness(3,0,0,0),
       CornerRadius=new CornerRadius(4),Padding=new Thickness(10,6,10,6),Margin=new Thickness(0,5,0,5),
       Child=BuildRichTextBlock(String.Join("\n",qLines.ToArray()),ParseHex("#CBD5E1"),12.6,19)
      };
      root.Children.Add(qBox);
      continue;
     }
     // Bullet or numbered list
     var ulM=Regex.Match(raw,@"^\s*[-*+]\s+(.+)$");
     var olM=Regex.Match(raw,@"^\s*(\d+)[.)]\s+(.+)$");
     if(ulM.Success||olM.Success){
      bool ordered=olM.Success;
      var listStack=new StackPanel{Margin=new Thickness(2,3,0,5)};
      while(idx<lines.Length){
       var m=ordered?Regex.Match(lines[idx],@"^\s*(\d+)[.)]\s+(.+)$"):Regex.Match(lines[idx],@"^\s*[-*+]\s+(.+)$");
       if(!m.Success)break;
       string marker=ordered?(m.Groups[1].Value+"."):"•";
       string itemText=ordered?m.Groups[2].Value:m.Groups[1].Value;
       var itemGrid=new Grid{Margin=new Thickness(0,1.5,0,1.5)};
       itemGrid.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(ordered?22:15)});
       itemGrid.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1,GridUnitType.Star)});
       itemGrid.Children.Add(new TextBlock{Text=marker,FontSize=12.5,Foreground=Solid(ParseHex("#38E8C6")),VerticalAlignment=VerticalAlignment.Top,Margin=new Thickness(0,1,0,0)});
       var itemBody=BuildRichTextBlock(itemText,baseFg,13.0,20);
       Grid.SetColumn(itemBody,1);
       itemGrid.Children.Add(itemBody);
       listStack.Children.Add(itemGrid);
       idx++;
      }
      root.Children.Add(listStack);
      continue;
     }
     // Paragraph
     var pLines=new List<string>();
     while(idx<lines.Length){
      string l=lines[idx],t=l.Trim();
      if(t==""||Regex.IsMatch(t,@"^(?:-{3,}|\*{3,}|_{3,})$")||Regex.IsMatch(t,@"^#{1,4}\s+")||t.StartsWith(">",StringComparison.Ordinal)||Regex.IsMatch(l,@"^\s*(?:[-*+]|\d+[.)])\s+"))break;
      if(t.IndexOf('|')>=0&&idx+1<lines.Length&&IsTableDivider(lines[idx+1]))break;
      pLines.Add(l);idx++;
     }
     if(pLines.Count>0){
      var ptb=BuildRichTextBlock(String.Join("\n",pLines.ToArray()),baseFg,13.2,20.5);
      ptb.Margin=new Thickness(0,root.Children.Count==0?0:3,0,4);
      root.Children.Add(ptb);
     }
    }
   }
   return root;
  }
 }
}
