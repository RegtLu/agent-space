using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Effects;
using System.Windows.Shapes;
using System.Windows.Threading;

namespace ANetDesktop {
 public sealed partial class Workbench {
  sealed class DustDot { public double X,Y,Z,Vx,Vy,R,A,Ph; public bool Warm; }
  sealed class CurveGeom { public double X0,Y0,Cx,Cy,X1,Y1; }
  sealed class SparkItem { public CurveGeom Curve; public Color Tint; public double T,Speed,Width,Alpha; }
  sealed class NodeRel { public int Index; public double Rx,Ry; public Dictionary<string,object> Raw; }
  sealed class MemberGeo {
   public Dictionary<string,object> Raw;
   public string Key,Name,Tone;
   public bool IsMe;
   public double Theta,Outer;
   public double AllX,AllY,AllS,EdgeX,EdgeY,EdgeS;
   public List<NodeRel> Nodes=new List<NodeRel>();
  }
  sealed class LabelBox { public FrameworkElement El; public double X,Y,W,H; public bool RightSide,Fixed; }

  Dictionary<string,object> currentGraph,currentThread;
  List<Dictionary<string,object>> agentConversations=new List<Dictionary<string,object>>();
  readonly Dictionary<string,string> agentWorkspacePref=new Dictionary<string,string>();
  readonly Dictionary<string,string> agentProfilePref=new Dictionary<string,string>();
  readonly Dictionary<string,string> agentModelPref=new Dictionary<string,string>();
  readonly Dictionary<string,string> agentEffortPref=new Dictionary<string,string>();
  readonly List<string> stagedChatFiles=new List<string>();
  int lastDesktopStepCount;
  string selectedAgentId="",selectedConvId="",lastRenderedChatKey="";
  string mapFocusKey="",hoverMemberKey="",hoverNodeRef="";
  bool hoverHub,chatSending,graphFetching,chatFetching,chatWideMode;
  double chatSavedWidth=430.0;
  double animSec=1.2,ptrX=-999,ptrY=-999;
  bool ptrInside;
  readonly List<DustDot> dustDots=new List<DustDot>();
  readonly List<SparkItem> activeSparks=new List<SparkItem>();
  double dustW,dustH;
  DispatcherTimer graphTimer,chatTimer,fxTimer;
  readonly ScaleTransform mapScale=new ScaleTransform(1.0,1.0);
  readonly TranslateTransform mapPan=new TranslateTransform(0.0,0.0);
  readonly TransformGroup mapTransform=new TransformGroup();
  bool mapDragging,mapDragMoved;
  Point mapDragStart,mapPanStart;
  string mapSearch="",firstSearchTag="";

  void InitNetworkMap(){
   Click("GraphRefresh",()=>RefreshGraph(true));
   Click("GraphFocusAll",()=>{SetMapFocus("");return Task.FromResult(true);});
   Click("GoLoginFromMap",()=>{Navigate("Account");return Task.FromResult(true);});
   Click("ChatClose",()=>{CloseChatPanel();return Task.FromResult(true);});
   Click("ChatExpand",()=>{ToggleChatWideMode();return Task.FromResult(true);});
   Click("ChatNewThread",()=>selectedAgentId==""?Task.FromResult(true):OpenAgentById(selectedAgentId,true,null));
   Click("ChatSend",SendChatMessage);
   Click("ChatRefresh",RefreshChat);
   Click("ChatRetry",RetryLastSend);
   Click("GraphZoomReset",()=>{ResetMapView();return Task.FromResult(true);});
   Click("ChatAttach",()=>{PickChatAttachments();return Task.FromResult(true);});
   DataObject.AddPastingHandler(Find<TextBox>("ChatInput"),OnChatInputPaste);
   var chatPanelEl=Find<Border>("ChatPanel");
   chatPanelEl.AllowDrop=true;
   chatPanelEl.DragOver+=(s,e)=>{if(e.Data.GetDataPresent(DataFormats.FileDrop)){e.Effects=DragDropEffects.Copy;e.Handled=true;}};
   chatPanelEl.Drop+=OnChatPanelDrop;
   Find<GridSplitter>("ChatSplitter").DragCompleted+=(s,e)=>{
    double w=Find<ColumnDefinition>("ChatColumn").ActualWidth;
    if(w>=340.0&&!chatWideMode)chatSavedWidth=w;
    if(currentGraph!=null&&page=="Network")DrawGraphCanvas();
   };
   Click("ChatWorkspaceBtn",()=>{
    var p=Find<WrapPanel>("ChatWorkspaceChoices");
    p.Visibility=p.Visibility==Visibility.Visible?Visibility.Collapsed:Visibility.Visible;
    Find<WrapPanel>("ChatProfileChoices").Visibility=Visibility.Collapsed;
    Find<WrapPanel>("ChatModelChoices").Visibility=Visibility.Collapsed;
    return Task.FromResult(true);
   });
   Click("ChatProfileBtn",()=>{
    var p=Find<WrapPanel>("ChatProfileChoices");
    p.Visibility=p.Visibility==Visibility.Visible?Visibility.Collapsed:Visibility.Visible;
    Find<WrapPanel>("ChatWorkspaceChoices").Visibility=Visibility.Collapsed;
    Find<WrapPanel>("ChatModelChoices").Visibility=Visibility.Collapsed;
    return Task.FromResult(true);
   });
   Click("ChatModelBtn",()=>{
    var p=Find<WrapPanel>("ChatModelChoices");
    p.Visibility=p.Visibility==Visibility.Visible?Visibility.Collapsed:Visibility.Visible;
    Find<WrapPanel>("ChatWorkspaceChoices").Visibility=Visibility.Collapsed;
    Find<WrapPanel>("ChatProfileChoices").Visibility=Visibility.Collapsed;
    return Task.FromResult(true);
   });

   var stage=Find<Grid>("MapStageGrid");
   stage.SizeChanged+=(s,e)=>{if(page=="Network"&&currentGraph!=null)DrawGraphCanvas();};
   stage.MouseMove+=OnMapMouseMove;
   stage.MouseLeave+=(s,e)=>{
    ptrInside=false;
    if(hoverMemberKey!=""||hoverNodeRef!=""||hoverHub){
     hoverMemberKey="";hoverNodeRef="";hoverHub=false;
     HideMapTooltip();
     if(currentGraph!=null)DrawGraphCanvas();
    }else{
     RenderBackdropField();
    }
   };
   // Zoom (mouse wheel, anchored at the cursor) and pan (drag empty space) share one transform for nodes, sparks and world auras.
   mapTransform.Children.Clear();
   mapTransform.Children.Add(mapScale);
   mapTransform.Children.Add(mapPan);
   Find<Canvas>("GraphCanvas").RenderTransform=mapTransform;
   Find<Canvas>("MapSparkCanvas").RenderTransform=mapTransform;
   stage.MouseWheel+=(s,e)=>{
    if(currentGraph==null)return;
    Point p=e.GetPosition(stage);
    double old=mapScale.ScaleX;
    double next=Clamp(old*(e.Delta>0?1.15:1.0/1.15),0.5,3.0);
    e.Handled=true;
    if(Math.Abs(next-old)<0.0001)return;
    double cx=(p.X-mapPan.X)/old,cy=(p.Y-mapPan.Y)/old;
    mapScale.ScaleX=next;mapScale.ScaleY=next;
    mapPan.X=p.X-cx*next;mapPan.Y=p.Y-cy*next;
    HideMapTooltip();
   };
   stage.MouseLeftButtonDown+=(s,e)=>{
    if(!Object.ReferenceEquals(e.OriginalSource,Find<Canvas>("GraphCanvas"))&&!Object.ReferenceEquals(e.OriginalSource,stage))return;
    mapDragging=true;mapDragMoved=false;
    mapDragStart=e.GetPosition(stage);
    mapPanStart=new Point(mapPan.X,mapPan.Y);
    stage.CaptureMouse();
   };
   stage.MouseLeftButtonUp+=(s,e)=>{
    if(!mapDragging)return;
    bool moved=mapDragMoved;
    mapDragging=false;mapDragMoved=false;
    stage.ReleaseMouseCapture();
    if(!moved&&mapFocusKey!="")SetMapFocus("");
   };
   stage.LostMouseCapture+=(s,e)=>{mapDragging=false;};
   var search=Find<TextBox>("GraphSearch");
   search.TextChanged+=(s,e)=>{
    mapSearch=search.Text.Trim();
    Find<TextBlock>("GraphSearchHint").Visibility=search.Text==""?Visibility.Visible:Visibility.Collapsed;
    if(currentGraph!=null)DrawGraphCanvas();
   };
   search.KeyDown+=(s,e)=>{
    if(e.Key==Key.Enter){e.Handled=true;FocusFirstSearchMatch();}
   };

   Find<TextBox>("ChatInput").PreviewKeyDown+=(s,e)=>{
    if(e.Key==Key.Enter&&Keyboard.Modifiers==ModifierKeys.None&&Find<Button>("ChatSend").IsEnabled){
     e.Handled=true;var _=SendChatMessage();
    }
   };
   window.PreviewKeyDown+=(s,e)=>{
    if(e.Key==Key.Escape&&page=="Network"){
     if(selectedAgentId!=""){CloseChatPanel();e.Handled=true;}
     else if(mapFocusKey!=""){SetMapFocus("");e.Handled=true;}
    }
   };

   if(!testing){
    graphTimer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(5)};
    graphTimer.Tick+=async(s,e)=>{if(!closing&&page=="Network"&&!graphFetching)await RefreshGraph(false);};
    chatTimer=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(750)};
    chatTimer.Tick+=async(s,e)=>{if(!closing&&page=="Network"&&selectedConvId!=""&&!chatFetching)await PollCurrentChat(false);};
    fxTimer=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(45)};
    fxTimer.Tick+=(s,e)=>{if(!closing&&page=="Network"&&currentGraph!=null)TickMapEffects(0.045);};
   }
  }

  void StartNetworkPage(){
   if(graphTimer!=null&&!graphTimer.IsEnabled)graphTimer.Start();
   if(fxTimer!=null&&!fxTimer.IsEnabled)fxTimer.Start();
   var _=RefreshGraph(false);
  }
  void StopGraphTimer(){
   if(graphTimer!=null)graphTimer.Stop();
   if(fxTimer!=null)fxTimer.Stop();
  }
  void StopNetworkTimers(){
   StopGraphTimer();
   if(chatTimer!=null)chatTimer.Stop();
  }
  void ResetNetworkState(){
   StopNetworkTimers();
   currentGraph=null;currentThread=null;agentConversations.Clear();
   selectedAgentId="";selectedConvId="";lastRenderedChatKey="";mapFocusKey="";
   Find<Canvas>("GraphCanvas").Children.Clear();
   Find<Canvas>("MapBackdropCanvas").Children.Clear();
   Find<Canvas>("MapSparkCanvas").Children.Clear();
   Find<TextBlock>("GraphSummary").Text="设备尚未登录连接";
   Find<TextBlock>("GraphLiveBadge").Text="";
   Find<Border>("GraphLockedOverlay").Visibility=Visibility.Visible;
   CloseChatPanel();
  }
  void CloseChatPanel(){
   if(chatTimer!=null)chatTimer.Stop();
   selectedAgentId="";selectedConvId="";currentThread=null;lastRenderedChatKey="";agentConversations.Clear();
   ResetChatRenderCache();
   var col=Find<ColumnDefinition>("ChatColumn");
   col.MinWidth=0;col.Width=new GridLength(0);
   Find<ColumnDefinition>("SplitterColumn").Width=new GridLength(0);
   Find<GridSplitter>("ChatSplitter").Visibility=Visibility.Collapsed;
   Find<Border>("ChatPanel").Visibility=Visibility.Collapsed;
   Find<Border>("ChatThreadBar").Visibility=Visibility.Collapsed;
   Find<Border>("ChatModelBar").Visibility=Visibility.Collapsed;
   if(currentGraph!=null&&page=="Network")DrawGraphCanvas();
  }

  void ToggleChatWideMode(){
   if(selectedAgentId=="")return;
   var col=Find<ColumnDefinition>("ChatColumn");
   if(!chatWideMode){
    if(col.ActualWidth>=340.0)chatSavedWidth=col.ActualWidth;
    chatWideMode=true;
   }else{
    chatWideMode=false;
   }
   ApplyChatColumnWidth();
   Find<Button>("ChatExpand").Content=chatWideMode?"还原":"宽屏";
   window.UpdateLayout();
   if(currentGraph!=null&&page=="Network")DrawGraphCanvas();
  }

  void ApplyChatColumnWidth(){
   var col=Find<ColumnDefinition>("ChatColumn");
   col.MinWidth=340.0;
   double totalW=Find<Grid>("NetworkPage").ActualWidth;
   if(totalW<=0)totalW=Math.Max(700.0,window.ActualWidth-272.0);
   double maxAllowed=Math.Max(380.0,totalW-256.0);
   double target=chatWideMode?Math.Min(maxAllowed,Math.Max(580.0,totalW*0.64)):Clamp(chatSavedWidth,360.0,maxAllowed);
   col.Width=new GridLength(Math.Round(target));
  }

  void ResetMapView(){
   mapScale.ScaleX=1.0;mapScale.ScaleY=1.0;mapPan.X=0.0;mapPan.Y=0.0;
   HideMapTooltip();
  }
  void FocusFirstSearchMatch(){
   if(mapSearch=="")return;
   if(firstSearchTag!=""){
    foreach(UIElement child in Find<Canvas>("GraphCanvas").Children){
     var fe=child as FrameworkElement;
     if(fe!=null&&firstSearchTag.Equals(fe.Tag)){fe.Focus();return;}
    }
   }
   Notice("没有找到名称包含「"+mapSearch+"」的节点。",true);
  }
  public void SetMapFocus(string key){
   mapFocusKey=key??"";
   HideMapTooltip();
   if(currentGraph!=null)DrawGraphCanvas();
  }

  Task<Dictionary<string,object>> ExchangeBg(Dictionary<string,object> req){
   return Task.Run(()=>client.Exchange(req));
  }

  Task<bool> activeGraphTask;
  public Task<bool> RefreshGraph(bool showNotice){
   if(activeGraphTask!=null&&!activeGraphTask.IsCompleted)return activeGraphTask;
   activeGraphTask=RefreshGraphCore(showNotice);
   return activeGraphTask;
  }
  async Task<bool> RefreshGraphCore(bool showNotice){
   if(graphFetching)return false;
   graphFetching=true;
   try{
    var res=await ExchangeBg(new Dictionary<string,object>{{"action","portal.graph"}});
    string st=Data.Text(res,"state");
    if(st=="not_logged_in"){
     currentGraph=null;
     Find<Canvas>("GraphCanvas").Children.Clear();
     Find<Canvas>("MapBackdropCanvas").Children.Clear();
     Find<Canvas>("MapSparkCanvas").Children.Clear();
     Find<TextBlock>("GraphSummary").Text="登录后显示团队连接图";
     Find<TextBlock>("GraphLockedText").Text=Data.Text(res,"message");
     Find<Border>("GraphLockedOverlay").Visibility=Visibility.Visible;
     if(showNotice)Notice(Data.Text(res,"message"),true);
     return false;
    }
    if(Data.Flag(res,"ok")||st=="ready"){
     currentGraph=Data.Child(res,"graph");
     string graphPortal=Data.Text(res,"portal");if(graphPortal!=""&&portalBaseUrl=="")portalBaseUrl=graphPortal;
     Find<Border>("GraphLockedOverlay").Visibility=Visibility.Collapsed;
     Find<TextBlock>("GraphSyncTime").Text=DateTime.Now.ToString("HH:mm:ss");
     DrawGraphCanvas();
     if(showNotice)Notice("连接图已同步。点击发光的绿色智能体即可直接对话。");
     return true;
    }
    if(showNotice)Notice(Data.Text(res,"message"),true);
    return false;
    }catch(Exception ex){
     DesktopLog.Write("portal.graph",ex);
     if(showNotice)Notice("暂时无法刷新连接图，请检查网络后重试。",true);
    return false;
   }finally{graphFetching=false;}
  }

  static double Clamp(double v,double lo,double hi){return v<lo?lo:(v>hi?hi:v);}
  static Color ParseHex(string hex){return (Color)ColorConverter.ConvertFromString(hex);}
  static SolidColorBrush Solid(Color c){var b=new SolidColorBrush(c);if(b.CanFreeze)b.Freeze();return b;}

  static RadialGradientBrush MakeCoralHubBrush(){
   var b=new RadialGradientBrush{Center=new Point(0.5,0.5),GradientOrigin=new Point(0.35,0.30),RadiusX=0.72,RadiusY=0.72};
   b.GradientStops.Add(new GradientStop(ParseHex("#FFA27A"),0.0));
   b.GradientStops.Add(new GradientStop(ParseHex("#FF5B36"),0.55));
   b.GradientStops.Add(new GradientStop(ParseHex("#B8341A"),1.0));
   if(b.CanFreeze)b.Freeze();
   return b;
  }
  static RadialGradientBrush MakeRadialGlow(Color c,double a0,double aMid){
   var b=new RadialGradientBrush{Center=new Point(0.5,0.5),GradientOrigin=new Point(0.5,0.5),RadiusX=0.5,RadiusY=0.5};
   b.GradientStops.Add(new GradientStop(Color.FromArgb((byte)Clamp(a0*255,0,255),c.R,c.G,c.B),0.0));
   b.GradientStops.Add(new GradientStop(Color.FromArgb((byte)Clamp(aMid*255,0,255),c.R,c.G,c.B),0.55));
   b.GradientStops.Add(new GradientStop(Color.FromArgb(0,c.R,c.G,c.B),1.0));
   if(b.CanFreeze)b.Freeze();
   return b;
  }

  static bool NodeWorking(Dictionary<string,object> n){
   var w=Data.Child(n,"work");
   if(w==null)return false;
   if(Data.Text(w,"state")=="running")return true;
   var counts=Data.Child(w,"counts");
   return Data.Num(counts,"running")>0;
  }
  static string NodeTone(Dictionary<string,object> n){
   string status=Data.Text(n,"status"),kind=Data.Text(n,"kind");
   bool redacted=Data.Flag(n,"redacted");
   if(status=="ready"&&kind=="agent"&&!redacted&&NodeWorking(n))return "busy";
   if(status=="ready")return kind=="device"?"info":"ok";
   if(status=="policy_pending"||status=="executor_pending"||status=="pending"||status=="bound")return "warn";
   return "off";
  }
  static string ToneHex(string tone,bool redacted){
   if(redacted&&tone=="off")return "#3B4455";
   switch(tone){
    case "ok":return "#38E8C6";
    case "busy":return "#B794FF";
    case "info":return "#62C5FF";
    case "warn":return "#FFB547";
    default:return "#556176";
   }
  }
  static string StatusChinese(string status,bool working){
   if(working)return "执行中";
   switch(status){
    case "ready":return "在线";
    case "policy_pending":return "待授权";
    case "executor_pending":return "待就绪";
    case "pending":case "bound":return "连接中";
    default:return "离线";
   }
  }
  static string ExecutorLabel(Dictionary<string,object> n){
   string kind=Data.Text(n,"kind");
   if(kind=="device")return "电脑";
   string ex=Data.Text(n,"executor").ToLowerInvariant();
   switch(ex){
    case "codex":return "Codex";
    case "pi":return "Pi";
    case "workbuddy":return "WorkBuddy";
    case "deepseek":case "deepseek_harness":return "DeepSeek";
    case "claude_code":return "Claude";
    case "custom":return "智能体";
    default:return ex==""?"智能体":ex;
   }
  }
  static string InitialText(string name){
   if(String.IsNullOrEmpty(name))return "?";
   string t=name.Trim();
   return t.Length==0?"?":t.Substring(0,1).ToUpperInvariant();
  }
  static string ClipText(string s,int max){
   if(String.IsNullOrEmpty(s))return "";
   return s.Length>max?s.Substring(0,max-1)+"…":s;
  }

  void EnsureDust(double w,double h){
   if(dustDots.Count>0&&Math.Abs(dustW-w)<40&&Math.Abs(dustH-h)<40)return;
   dustW=w;dustH=h;dustDots.Clear();
   long seed=11;
   int count=(int)Clamp((w*h)/9500.0,44,120);
   for(int i=0;i<count;i++){
    seed=(seed*16807)%2147483647; double r1=seed/2147483647.0;
    seed=(seed*16807)%2147483647; double r2=seed/2147483647.0;
    seed=(seed*16807)%2147483647; double r3=seed/2147483647.0;
    seed=(seed*16807)%2147483647; double r4=seed/2147483647.0;
    seed=(seed*16807)%2147483647; double r5=seed/2147483647.0;
    dustDots.Add(new DustDot{
     X=r1*w,Y=r2*h,Z=0.3+r3*0.7,
     Vx=(r4-0.5)*7.5,Vy=(r5-0.5)*7.5,
     R=0.7+r3*1.1,A=0.14+r4*0.30,Ph=r5*6.28,Warm=r2<0.20
    });
   }
  }

  List<MemberGeo> cachedGeo=new List<MemberGeo>();
  Dictionary<string,Point> cachedMemberPos=new Dictionary<string,Point>();
  Dictionary<string,double> cachedMemberScale=new Dictionary<string,double>();
  Dictionary<string,Point> cachedNodePos=new Dictionary<string,Point>();
  List<CurveGeom> cachedLiveCurves=new List<CurveGeom>();
  double cachedW=780,cachedH=600,cachedCx=390,cachedCy=300,cachedRx=260,cachedRy=195,cachedHubScale=1.0,cachedHubOpacity=1.0;

  void ComputeMapGeometry(double W,double H){
   cachedGeo.Clear();cachedMemberPos.Clear();cachedMemberScale.Clear();cachedNodePos.Clear();
   cachedW=W;cachedH=H;cachedCx=W*0.5;cachedCy=H*0.5;
   bool narrow=W<660;

   var rawMembers=new List<Dictionary<string,object>>();
   foreach(var m in Data.Rows(currentGraph,"members"))rawMembers.Add(m);
   // Ensure is_me sits at index 0 (theta = PI, spacious left side) just like Web Portal
   rawMembers.Sort((a,b)=>{
    bool am=Data.Flag(a,"is_me"),bm=Data.Flag(b,"is_me");
    return am==bm?0:(am?-1:1);
   });

   int M=rawMembers.Count;
   if(M==0)return;
   if(mapFocusKey!=""&&!rawMembers.Exists(m=>Data.Text(m,"key")==mapFocusKey))mapFocusKey="";

   double maxOuter=36.0;
   for(int i=0;i<M;i++){
    var m=rawMembers[i];
    string mKey=Data.Text(m,"key"),mName=Data.Text(m,"name");
    bool isMe=Data.Flag(m,"is_me");
    double theta=M==1?Math.PI:(Math.PI+(2.0*Math.PI*i)/M);
    var indexedNodes=new List<KeyValuePair<int,Dictionary<string,object>>>();
    int rawIdx=0;
    foreach(var n in Data.Rows(m,"nodes")){indexedNodes.Add(new KeyValuePair<int,Dictionary<string,object>>(rawIdx,n));rawIdx++;}
    indexedNodes.Sort((a,b)=>{
     int pa=(Data.Text(a.Value,"kind")=="agent"&&Data.Flag(a.Value,"receive_ready")&&Data.Text(a.Value,"status")=="ready")?0:(Data.Text(a.Value,"status")=="ready"?1:2);
     int pb=(Data.Text(b.Value,"kind")=="agent"&&Data.Flag(b.Value,"receive_ready")&&Data.Text(b.Value,"status")=="ready")?0:(Data.Text(b.Value,"status")=="ready"?1:2);
     return pa!=pb?pa.CompareTo(pb):a.Key.CompareTo(b.Key);
    });

    var rings=new List<List<int>>();
    bool focusedHere=mapFocusKey==mKey;
    for(int j=0;j<indexedNodes.Count;j++){
     int k=focusedHere?(j<8?0:(1+(j-8)/10)):(j<5?0:(1+(j-5)/7));
     while(rings.Count<=k)rings.Add(new List<int>());
     rings[k].Add(j);
    }

    var mg=new MemberGeo{Raw=m,Key=mKey,Name=mName,IsMe=isMe,Theta=theta,Outer=34.0};
    bool hasOk=false,hasWarn=false;
    for(int j=0;j<indexedNodes.Count;j++){
     string t=NodeTone(indexedNodes[j].Value);
     if(t=="ok"||t=="busy")hasOk=true;
     else if(t=="warn")hasWarn=true;
    }
    mg.Tone=hasOk?"ok":(hasWarn?"warn":"off");

    var relByOrig=new NodeRel[indexedNodes.Count];
    for(int k=0;k<rings.Count;k++){
     var ring=rings[k];
     double r=focusedHere?(74.0+38.0*k):(66.0+32.0*k);
     if(r>mg.Outer)mg.Outer=r;
     double maxSpan=focusedHere?(k>0?320.0:280.0):(k>0?176.0:144.0);
     double stepDeg=focusedHere?46.0:38.0;
     double spanDeg=ring.Count<=1?0.0:Math.Min(maxSpan,stepDeg*(ring.Count-1));
     double span=spanDeg*Math.PI/180.0;
     for(int jj=0;jj<ring.Count;jj++){
      int sortedPos=ring[jj];
      var entry=indexedNodes[sortedPos];
      double ang=ring.Count<=1?theta:(theta+((double)jj/(ring.Count-1)-0.5)*span);
      relByOrig[entry.Key]=new NodeRel{Index=entry.Key,Rx=Math.Cos(ang)*r,Ry=Math.Sin(ang)*r,Raw=entry.Value};
     }
    }
    for(int j=0;j<relByOrig.Length;j++)mg.Nodes.Add(relByOrig[j]);
    if(mg.Outer+8.0>maxOuter)maxOuter=mg.Outer+8.0;
    cachedGeo.Add(mg);
   }

   cachedRx=(narrow?0.30:0.355)*W;
   cachedRy=(narrow?0.33:0.325)*H;
   double chord=M>1?2.0*((cachedRx+cachedRy)*0.5)*Math.Sin(Math.PI/M):9999.0;
   double sAll=Clamp((chord*0.5-14.0)/maxOuter,0.52,1.12);
   bool wideLabels=W>=780&&sAll>=0.86;

   for(int i=0;i<cachedGeo.Count;i++){
    var it=cachedGeo[i];
    if(M==1){
     it.AllX=cachedCx-Math.Min(155.0,W*0.22);
     it.AllY=cachedCy;
     it.AllS=1.05;
    }else{
     double padX=it.Outer*sAll+(wideLabels?96.0:58.0);
     double padY=it.Outer*sAll+44.0;
     double rawX=cachedCx+Math.Cos(it.Theta)*cachedRx;
     double rawY=cachedCy+Math.Sin(it.Theta)*cachedRy;
     it.AllX=W>padX*2?Clamp(rawX,padX,W-padX):cachedCx;
     it.AllY=H>padY*2?Clamp(rawY,Math.Max(padY,66.0),H-Math.Max(padY,48.0)):cachedCy;
     it.AllS=sAll;
    }
    double ex=it.Outer*0.40+30.0,ey=it.Outer*0.40+44.0;
    double erx=cachedCx+Math.Cos(it.Theta)*(narrow?0.40:0.43)*W;
    double ery=cachedCy+Math.Sin(it.Theta)*0.39*H;
    it.EdgeX=W>ex*2?Clamp(erx,ex,W-ex):cachedCx;
    it.EdgeY=H>ey*2?Clamp(ery,Math.Max(ey,92.0),H-ey):cachedCy;
    it.EdgeS=0.42;

    double mx,my,ms;
    if(mapFocusKey==""){mx=it.AllX;my=it.AllY;ms=it.AllS;}
    else if(mapFocusKey==it.Key){
     mx=cachedCx;my=cachedCy;
     ms=Clamp((Math.Min(H*0.35,W*0.31)-10.0)/it.Outer,0.92,1.78);
    }else{mx=it.EdgeX;my=it.EdgeY;ms=it.EdgeS;}

    cachedMemberPos[it.Key]=new Point(mx,my);
    cachedMemberScale[it.Key]=ms;
    for(int j=0;j<it.Nodes.Count;j++){
     var nr=it.Nodes[j];
     cachedNodePos[it.Key+":"+j]=new Point(mx+nr.Rx*ms,my+nr.Ry*ms);
    }
   }
   cachedHubScale=mapFocusKey==""?1.0:0.52;
   cachedHubOpacity=mapFocusKey==""?1.0:0.26;
  }

  static Point EvalQuad(CurveGeom g,double t){
   double u=1.0-t;
   return new Point(u*u*g.X0+2.0*u*t*g.Cx+t*t*g.X1,u*u*g.Y0+2.0*u*t*g.Cy+t*t*g.Y1);
  }
  CurveGeom BuildLinkCurve(Point a,string aKey,bool aHub,Point b,string bKey,bool bHub){
   double mx=(a.X+b.X)*0.5,my=(a.Y+b.Y)*0.5,dx=b.X-a.X,dy=b.Y-a.Y;
   double len=Math.Sqrt(dx*dx+dy*dy);if(len<1.0)len=1.0;
   double qx,qy;
   if(aKey!=""&&aKey==bKey&&cachedMemberPos.ContainsKey(aKey)){
    Point h=cachedMemberPos[aKey];
    double ox=mx-h.X,oy=my-h.Y,ol=Math.Sqrt(ox*ox+oy*oy);
    double ux=ol>2.0?ox/ol:-dy/len,uy=ol>2.0?oy/ol:dx/len;
    qx=mx+ux*(len*0.42+22.0);qy=my+uy*(len*0.42+22.0);
   }else if(aHub||bHub){
    qx=mx-dy*0.16;qy=my+dx*0.16;
   }else{
    qx=mx+(cachedCx-mx)*0.54-dy*0.14;
    qy=my+(cachedCy-my)*0.54+dx*0.14;
   }
   return new CurveGeom{X0=a.X,Y0=a.Y,Cx=qx,Cy=qy,X1=b.X,Y1=b.Y};
  }
  static System.Windows.Shapes.Path MakeQuadPath(CurveGeom g,Brush stroke,double thick,double opacity,DoubleCollection dash){
   var fig=new PathFigure{StartPoint=new Point(g.X0,g.Y0),IsClosed=false};
   fig.Segments.Add(new QuadraticBezierSegment(new Point(g.Cx,g.Cy),new Point(g.X1,g.Y1),true));
   var geom=new PathGeometry();geom.Figures.Add(fig);
   var p=new System.Windows.Shapes.Path{Data=geom,Stroke=stroke,StrokeThickness=thick,Opacity=opacity,StrokeStartLineCap=PenLineCap.Round,StrokeEndLineCap=PenLineCap.Round,IsHitTestVisible=false};
   if(dash!=null)p.StrokeDashArray=dash;
   return p;
  }

  void SpawnSpark(CurveGeom curve,Color tint,double speed,double width,double alpha,double initialT){
   if(curve==null)return;
   if(activeSparks.Count>24)activeSparks.RemoveAt(0);
   activeSparks.Add(new SparkItem{Curve=curve,Tint=tint,T=initialT,Speed=speed,Width=width,Alpha=alpha});
  }

  void RenderBackdropField(){
   var bg=Find<Canvas>("MapBackdropCanvas");
   bg.Children.Clear();
   if(currentGraph==null)return;
   EnsureDust(cachedW,cachedH);
   var worldBg=new Canvas{RenderTransform=mapTransform,IsHitTestVisible=false};
   bg.Children.Add(worldBg);

   // 1. Subtle orbit guide ellipse
   if(cachedGeo.Count>1&&mapFocusKey==""){
    var orbit=new Ellipse{Width=cachedRx*2,Height=cachedRy*2,Stroke=Brush("#1294A3B8"),StrokeThickness=1,StrokeDashArray=new DoubleCollection{2,6},IsHitTestVisible=false};
    Canvas.SetLeft(orbit,cachedCx-cachedRx);Canvas.SetTop(orbit,cachedCy-cachedRy);
    worldBg.Children.Add(orbit);
   }

   // 2. Hub warm breathing aura + radar pulse ring
   double hubGlowR=150.0*cachedHubScale;
   double breath=0.13+0.03*Math.Sin(animSec*1.6);
   var hubAura=new Ellipse{Width=hubGlowR*2,Height=hubGlowR*2,Fill=MakeRadialGlow(ParseHex("#FF5B36"),breath*cachedHubOpacity,0.04*cachedHubOpacity),IsHitTestVisible=false};
   Canvas.SetLeft(hubAura,cachedCx-hubGlowR);Canvas.SetTop(hubAura,cachedCy-hubGlowR);
   worldBg.Children.Add(hubAura);

   double pulseK=(animSec%4.2)/4.2;
   double pulseR=(34.0+pulseK*165.0)*cachedHubScale;
   var pulseRing=new Ellipse{Width=pulseR*2,Height=pulseR*2,Stroke=Solid(Color.FromArgb((byte)Clamp((1.0-pulseK)*46*cachedHubOpacity,0,255),255,145,84)),StrokeThickness=1.1,IsHitTestVisible=false};
   Canvas.SetLeft(pulseRing,cachedCx-pulseR);Canvas.SetTop(pulseRing,cachedCy-pulseR);
   worldBg.Children.Add(pulseRing);

   // 3. Member soft radial auras (for me, focused, or hovered member)
   for(int i=0;i<cachedGeo.Count;i++){
    var it=cachedGeo[i];
    bool showAura=it.IsMe||mapFocusKey==it.Key||hoverMemberKey==it.Key;
    if(!showAura)continue;
    Point mp=cachedMemberPos[it.Key];
    double s=cachedMemberScale[it.Key];
    double ar=(it.Outer+34.0)*s;
    Color ac=it.IsMe?ParseHex("#FF7452"):ParseHex("#38E8C6");
    double a0=(hoverMemberKey==it.Key||mapFocusKey==it.Key)?0.20:0.11;
    var aura=new Ellipse{Width=ar*2,Height=ar*2,Fill=MakeRadialGlow(ac,a0,a0*0.28),IsHitTestVisible=false};
    Canvas.SetLeft(aura,mp.X-ar);Canvas.SetTop(aura,mp.Y-ar);
    worldBg.Children.Add(aura);
   }

   // 4. Drifting starfield dust
   double parX=ptrInside?(ptrX-cachedW*0.5)*-0.015:0.0;
   double parY=ptrInside?(ptrY-cachedH*0.5)*-0.015:0.0;
   for(int i=0;i<dustDots.Count;i++){
    var d=dustDots[i];
    double a=d.A*(0.68+0.32*Math.Sin(animSec*1.3+d.Ph));
    byte alpha=(byte)Clamp(a*255,0,255);
    Color dc=d.Warm?Color.FromArgb(alpha,255,172,132):Color.FromArgb(alpha,168,216,238);
    var dot=new Ellipse{Width=d.R*2,Height=d.R*2,Fill=Solid(dc),IsHitTestVisible=false};
    double dx=(d.X+parX*d.Z+cachedW)%cachedW,dy=(d.Y+parY*d.Z+cachedH)%cachedH;
    Canvas.SetLeft(dot,dx);Canvas.SetTop(dot,dy);
    bg.Children.Add(dot);
   }

   // 5. Pointer cyan spotlight
   if(ptrInside&&ptrX>=0&&ptrY>=0){
    double spotR=195.0;
    var spot=new Ellipse{Width=spotR*2,Height=spotR*2,Fill=MakeRadialGlow(ParseHex("#38E8C6"),0.09,0.025),IsHitTestVisible=false};
    Canvas.SetLeft(spot,ptrX-spotR);Canvas.SetTop(spot,ptrY-spotR);
    bg.Children.Add(spot);
   }
  }

  void RenderSparkCanvas(){
   var sc=Find<Canvas>("MapSparkCanvas");
   sc.Children.Clear();
   for(int i=0;i<activeSparks.Count;i++){
    var s=activeSparks[i];
    double head=Clamp(s.T,0.0,1.0),tail=Math.Max(0.0,head-0.28);
    int segs=10;
    Point prev=EvalQuad(s.Curve,tail);
    for(int k=1;k<=segs;k++){
     double u=tail+(head-tail)*k/segs;
     Point pt=EvalQuad(s.Curve,u);
     double f=(double)(k*k)/(segs*segs);
     var glowLine=new Line{X1=prev.X,Y1=prev.Y,X2=pt.X,Y2=pt.Y,Stroke=Solid(Color.FromArgb((byte)Clamp(75*f*s.Alpha,0,255),s.Tint.R,s.Tint.G,s.Tint.B)),StrokeThickness=s.Width*3.6*(0.4+0.6*f),StrokeStartLineCap=PenLineCap.Round,StrokeEndLineCap=PenLineCap.Round,IsHitTestVisible=false};
     sc.Children.Add(glowLine);
     var coreLine=new Line{X1=prev.X,Y1=prev.Y,X2=pt.X,Y2=pt.Y,Stroke=Solid(Color.FromArgb((byte)Clamp(225*f*s.Alpha,0,255),255,244,235)),StrokeThickness=s.Width*(0.35+0.65*f),StrokeStartLineCap=PenLineCap.Round,StrokeEndLineCap=PenLineCap.Round,IsHitTestVisible=false};
     sc.Children.Add(coreLine);
     prev=pt;
    }
    Point hp=EvalQuad(s.Curve,head);
    double gr=11.0;
    var headGlow=new Ellipse{Width=gr*2,Height=gr*2,Fill=MakeRadialGlow(s.Tint,0.80*s.Alpha,0.28*s.Alpha),IsHitTestVisible=false};
    Canvas.SetLeft(headGlow,hp.X-gr);Canvas.SetTop(headGlow,hp.Y-gr);
    sc.Children.Add(headGlow);
    var headCore=new Ellipse{Width=4.4,Height=4.4,Fill=Solid(Color.FromArgb((byte)Clamp(245*s.Alpha,0,255),255,255,255)),IsHitTestVisible=false};
    Canvas.SetLeft(headCore,hp.X-2.2);Canvas.SetTop(headCore,hp.Y-2.2);
    sc.Children.Add(headCore);
   }
  }

  void TickMapEffects(double dt){
   animSec+=dt;
   for(int i=0;i<dustDots.Count;i++){
    var d=dustDots[i];
    d.X=(d.X+d.Vx*dt*d.Z+cachedW)%Math.Max(1.0,cachedW);
    d.Y=(d.Y+d.Vy*dt*d.Z+cachedH)%Math.Max(1.0,cachedH);
   }
   for(int i=activeSparks.Count-1;i>=0;i--){
    activeSparks[i].T+=activeSparks[i].Speed*dt;
    if(activeSparks[i].T>=1.0)activeSparks.RemoveAt(i);
   }
   if(cachedLiveCurves.Count>0&&activeSparks.Count<3&&((int)(animSec*20))%16==0){
    SpawnSpark(cachedLiveCurves[0],ParseHex("#38E8C6"),0.82,2.0,0.92,0.02);
   }
   RenderBackdropField();
   RenderSparkCanvas();
  }

  void OnMapMouseMove(object sender,MouseEventArgs e){
   var stage=Find<Grid>("MapStageGrid");
   Point p=e.GetPosition(stage);
   ptrX=p.X;ptrY=p.Y;ptrInside=true;
   if(mapDragging){
    double dx=p.X-mapDragStart.X,dy=p.Y-mapDragStart.Y;
    if(!mapDragMoved&&Math.Abs(dx)+Math.Abs(dy)>4.0)mapDragMoved=true;
    if(mapDragMoved){mapPan.X=mapPanStart.X+dx;mapPan.Y=mapPanStart.Y+dy;HideMapTooltip();return;}
   }
   if(Find<Border>("MapTooltip").Visibility==Visibility.Visible){
    PositionTooltip(p);
   }
   if(testing)RenderBackdropField();
  }

  void ShowMapTooltip(string title,string meta,string extra,string hint){
   Find<TextBlock>("MapTipTitle").Text=title;
   Find<TextBlock>("MapTipMeta").Text=meta;
   var ex=Find<TextBlock>("MapTipExtra");
   ex.Text=extra??"";
   ex.Visibility=String.IsNullOrEmpty(extra)?Visibility.Collapsed:Visibility.Visible;
   Find<TextBlock>("MapTipHint").Text=hint;
   var tip=Find<Border>("MapTooltip");
   tip.Visibility=Visibility.Visible;
   if(ptrX>=0&&ptrY>=0)PositionTooltip(new Point(ptrX,ptrY));
  }
  void PositionTooltip(Point p){
   var tip=Find<Border>("MapTooltip");
   double tx=Clamp(p.X+16.0,12.0,Math.Max(20.0,cachedW-265.0));
   double ty=Clamp(p.Y+16.0,12.0,Math.Max(20.0,cachedH-105.0));
   Canvas.SetLeft(tip,tx);Canvas.SetTop(tip,ty);
  }
  void HideMapTooltip(){
   Find<Border>("MapTooltip").Visibility=Visibility.Collapsed;
  }

  void ResolveLinkEnd(Dictionary<string,object> l,string field,out Point pt,out string mKey,out bool isHub){
   pt=new Point(cachedCx,cachedCy);mKey="";isHub=true;
   object raw;
   if(l!=null&&l.TryGetValue(field,out raw)&&raw is IEnumerable&&!(raw is string)){
    var parts=new List<object>();
    foreach(var x in (IEnumerable)raw)parts.Add(x);
    if(parts.Count==2){
     string k=Convert.ToString(parts[0]),nRef=k+":"+Convert.ToString(parts[1]);
     Point np;
     if(cachedNodePos.TryGetValue(nRef,out np)){pt=np;mKey=k;isHub=false;return;}
    }
    if(parts.Count>=1){
     string k=Convert.ToString(parts[0]);
     Point mp;
     if(cachedMemberPos.TryGetValue(k,out mp)){pt=mp;mKey=k;isHub=false;return;}
    }
   }
  }

  string RefDisplayName(Dictionary<string,object> l,string field){
   object raw;
   if(l!=null&&l.TryGetValue(field,out raw)&&raw is IEnumerable&&!(raw is string)){
    var parts=new List<object>();
    foreach(var x in (IEnumerable)raw)parts.Add(x);
    if(parts.Count>=1){
     string k=Convert.ToString(parts[0]);
     var m=cachedGeo.Find(x=>x.Key==k);
     if(m!=null){
      if(parts.Count==2){
       int idx;
       if(Int32.TryParse(Convert.ToString(parts[1]),out idx)&&idx>=0&&idx<m.Nodes.Count){
        var nr=m.Nodes[idx].Raw;
        string nm=Data.Text(nr,"name");
        if(Data.Flag(nr,"redacted"))nm=Data.Text(nr,"kind")=="device"?"电脑":"私有智能体";
        return ClipText(nm==""?"节点":nm,12);
       }
      }
      return ClipText(m.Name,10);
     }
    }
   }
   return "智能体网络";
  }

  void DrawGraphCanvas(){
   var canvas=Find<Canvas>("GraphCanvas");
   // Remember which node/member owns keyboard focus so the periodic redraw does not drop it.
   string refocusTag=null;
   var focusedEl=Keyboard.FocusedElement as FrameworkElement;
   if(focusedEl!=null&&Object.ReferenceEquals(focusedEl.Parent,canvas)&&focusedEl.Tag is string)refocusTag=(string)focusedEl.Tag;
   canvas.Children.Clear();
   firstSearchTag="";
   int searchMatches=0;
   cachedLiveCurves.Clear();
   activeSparks.Clear();
   if(currentGraph==null)return;

   var stage=Find<Grid>("MapStageGrid");
   double W=stage.ActualWidth>240?stage.ActualWidth:(window.ActualWidth>400?window.ActualWidth-244-(Find<Border>("ChatPanel").Visibility==Visibility.Visible?410:0):820);
   double H=stage.ActualHeight>240?stage.ActualHeight:(window.ActualHeight>400?window.ActualHeight-64:660);
   Find<Border>("GraphSyncBadge").Visibility=W>=680?Visibility.Visible:Visibility.Collapsed;
   Find<TextBlock>("GraphLiveBadge").Visibility=W>=460?Visibility.Visible:Visibility.Collapsed;

   ComputeMapGeometry(W,H);
   RenderBackdropField();

   int onlineAgents=0;
   for(int i=0;i<cachedGeo.Count;i++){
    var m=cachedGeo[i];
    for(int j=0;j<m.Nodes.Count;j++){
     var n=m.Nodes[j].Raw;
     if(Data.Text(n,"kind")=="agent"&&Data.Text(n,"status")=="ready")onlineAgents++;
    }
   }
   Find<TextBlock>("GraphSummary").Text=String.Format("{0} 位成员 · {1} 个智能体在线",cachedGeo.Count,onlineAgents);

   // Focus bar state
   var focusMember=mapFocusKey==""?null:cachedGeo.Find(x=>x.Key==mapFocusKey);
   if(focusMember!=null){
    int agCnt=0,devCnt=0,readyCnt=0;
    for(int j=0;j<focusMember.Nodes.Count;j++){
     var n=focusMember.Nodes[j].Raw;
     if(Data.Text(n,"kind")=="agent")agCnt++;else devCnt++;
     if(Data.Text(n,"status")=="ready")readyCnt++;
    }
    Find<TextBlock>("GraphFocusTitle").Text=focusMember.Name+(focusMember.IsMe?" · 我":"");
    Find<TextBlock>("GraphFocusDetail").Text=String.Format("{0} 个智能体 · {1} 台电脑 · {2} 个在线",agCnt,devCnt,readyCnt);
    Find<StackPanel>("GraphFocusBar").Visibility=Visibility.Visible;
    Find<TextBlock>("MapHintText").Visibility=Visibility.Collapsed;
   }else{
    Find<StackPanel>("GraphFocusBar").Visibility=Visibility.Collapsed;
    Find<TextBlock>("MapHintText").Visibility=W>=700?Visibility.Visible:Visibility.Collapsed;
   }

   bool anyHighlight=hoverHub||hoverMemberKey!=""||hoverNodeRef!="";

   // 1. Curved Hub Wires (hub -> member)
   for(int i=0;i<cachedGeo.Count;i++){
    var it=cachedGeo[i];
    Point mp=cachedMemberPos[it.Key];
    double dx=mp.X-cachedCx,dy=mp.Y-cachedCy;
    var hw=new CurveGeom{X0=cachedCx,Y0=cachedCy,Cx=cachedCx+dx*0.5-dy*0.12,Cy=cachedCy+dy*0.5+dx*0.12,X1=mp.X,Y1=mp.Y};
    bool wireHot=hoverHub||hoverMemberKey==it.Key||mapFocusKey==it.Key;
    string wHex=it.Tone=="ok"?"#38E8C6":(it.Tone=="warn"?"#FFB547":"#64748B");
    double wOp=wireHot?0.72:(anyHighlight?0.12:(it.Tone=="ok"?0.32:0.18));
    var dash=wireHot?null:(it.Tone=="ok"?new DoubleCollection{1.5,5.5}:new DoubleCollection{2,6});
    canvas.Children.Add(MakeQuadPath(hw,Brush(wHex),wireHot?1.8:1.15,wOp,dash));
   }

   // 2. Synapse A2A Links + Live Direct Chat Flow + Live Feed
   var linksList=new List<Dictionary<string,object>>();
   int liveLinkCount=0;
   foreach(var l in Data.Rows(currentGraph,"links")){
    linksList.Add(l);
    if(Data.Flag(l,"live"))liveLinkCount++;
   }
   bool activeChatBusy=selectedAgentId!=""&&currentThread!=null&&IsThreadBusy(Data.Text(currentThread,"state"));
   if(activeChatBusy){
    var meGeo=cachedGeo.Find(x=>x.IsMe);
    string targetMKey="";int targetNIdx=-1;
    for(int gi=0;gi<cachedGeo.Count;gi++){
     for(int nj=0;nj<cachedGeo[gi].Nodes.Count;nj++){
      if(Data.Text(cachedGeo[gi].Nodes[nj].Raw,"id")==selectedAgentId){targetMKey=cachedGeo[gi].Key;targetNIdx=nj;break;}
     }
     if(targetNIdx>=0)break;
    }
    if(meGeo!=null&&targetMKey!=""&&targetNIdx>=0){
     linksList.Insert(0,new Dictionary<string,object>{
      {"from",new object[]{meGeo.Key}},
      {"to",new object[]{targetMKey,targetNIdx}},
      {"live",true},
      {"refused",false}
     });
     liveLinkCount++;
    }
   }
   Find<TextBlock>("GraphLiveBadge").Text=liveLinkCount>0?String.Format("· {0} 条交互进行中",liveLinkCount):(linksList.Count>0?String.Format("· {0} 条近期连线",linksList.Count):"");

   for(int i=0;i<linksList.Count;i++){
    var l=linksList[i];
    Point pFrom,pTo;string kFrom,kTo;bool hFrom,hTo;
    ResolveLinkEnd(l,"from",out pFrom,out kFrom,out hFrom);
    ResolveLinkEnd(l,"to",out pTo,out kTo,out hTo);
    var cg=BuildLinkCurve(pFrom,kFrom,hFrom,pTo,kTo,hTo);
    bool live=Data.Flag(l,"live"),refused=Data.Flag(l,"refused");
    bool hot=hoverHub||(hoverMemberKey!=""&&(hoverMemberKey==kFrom||hoverMemberKey==kTo));
    string lHex=refused?"#FF6A5C":(live?"#6EE7D8":"#FF9154");
    if(live&&!refused){
     cachedLiveCurves.Add(cg);
     canvas.Children.Add(MakeQuadPath(cg,Brush("#38E8C6"),5.5,0.14,null));
    }
    double lOp=hot?0.88:(live?0.75:(anyHighlight?0.16:0.32));
    var lDash=live?new DoubleCollection{6,4}:new DoubleCollection{1.5,5};
    canvas.Children.Add(MakeQuadPath(cg,Brush(lHex),hot?2.0:(live?1.6:1.1),lOp,hot?null:lDash));
   }

   // Update A2A feed panel (up to 3 rows when spacious & unfocused)
   var feedPanel=Find<StackPanel>("MapFeedPanel");
   var feedList=Find<StackPanel>("MapFeedList");
   feedList.Children.Clear();
   if(linksList.Count>0&&mapFocusKey==""&&W>=680){
    int take=Math.Min(3,linksList.Count);
    for(int i=0;i<take;i++){
     var l=linksList[i];
     bool live=Data.Flag(l,"live"),refused=Data.Flag(l,"refused");
     var rowBorder=new Border{CornerRadius=new CornerRadius(7),Padding=new Thickness(8,4,8,4),Margin=new Thickness(0,0,0,3),Background=Brush("#B80C1018"),BorderBrush=Brush(live?"#3338E8C6":"#1F293B"),BorderThickness=new Thickness(1),Opacity=i==0?1.0:(i==1?0.76:0.55)};
     var g=new Grid();
     g.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1,GridUnitType.Star)});
     g.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
     var left=new StackPanel{Orientation=Orientation.Horizontal};
     left.Children.Add(new TextBlock{Text=RefDisplayName(l,"from"),FontSize=11,FontWeight=FontWeights.SemiBold,Foreground=Brush("#E2E8F0")});
     left.Children.Add(new TextBlock{Text=" → ",FontSize=11,FontWeight=FontWeights.Bold,Foreground=Brush(refused?"#FF7A6B":"#FF9154")});
     left.Children.Add(new TextBlock{Text=RefDisplayName(l,"to"),FontSize=11,FontWeight=FontWeights.SemiBold,Foreground=Brush("#E2E8F0")});
     g.Children.Add(left);
     var stateTag=new TextBlock{Text=refused?"被拒绝":(live?"进行中":"已连接"),FontSize=10.5,Foreground=Brush(refused?"#FF7A6B":(live?"#38E8C6":"#8B96AB")),Margin=new Thickness(8,0,0,0),VerticalAlignment=VerticalAlignment.Center};
     Grid.SetColumn(stateTag,1);
     g.Children.Add(stateTag);
     rowBorder.Child=g;
     feedList.Children.Add(rowBorder);
    }
    feedPanel.Visibility=Visibility.Visible;
   }else{
    feedPanel.Visibility=Visibility.Collapsed;
   }

   // 3. Central Hub ("派")
   var hubWrap=new Grid{Width=124*cachedHubScale,Height=124*cachedHubScale,Opacity=cachedHubOpacity,Cursor=mapFocusKey!=""?Cursors.Hand:Cursors.Arrow};
   double rSlow=60*cachedHubScale,rMid=45*cachedHubScale,rCore=30*cachedHubScale;
   hubWrap.Children.Add(new Ellipse{Width=rSlow*2,Height=rSlow*2,Stroke=Brush("#26FF9154"),StrokeThickness=1,StrokeDashArray=new DoubleCollection{3,6},HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center,IsHitTestVisible=false});
   hubWrap.Children.Add(new Ellipse{Width=rMid*2,Height=rMid*2,Stroke=Brush("#48FF9154"),StrokeThickness=1.1,HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center,IsHitTestVisible=false});
   var hubCore=new Border{
    Width=rCore*2,Height=rCore*2,CornerRadius=new CornerRadius(rCore),
    Background=MakeCoralHubBrush(),BorderBrush=Brush("#99FFD0BA"),BorderThickness=new Thickness(1.2),
    HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center,
    Effect=new DropShadowEffect{Color=ParseHex("#FF5B36"),BlurRadius=22,ShadowDepth=0,Opacity=0.52}
   };
   hubCore.Child=new TextBlock{Text="派",FontSize=Math.Max(13,20*cachedHubScale),FontWeight=FontWeights.Bold,Foreground=Brush("#FFF7F2"),HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center};
   hubWrap.Children.Add(hubCore);
   hubWrap.MouseEnter+=(s,e)=>{
    hoverHub=true;hoverMemberKey="";hoverNodeRef="";
     ShowMapTooltip("ANet · 智能体网络",String.Format("{0} 位成员 · {1} 个智能体在线",cachedGeo.Count,onlineAgents),linksList.Count>0?String.Format("最近记录 {0} 条跨节点交互",linksList.Count):"",mapFocusKey!=""?"点击返回全部成员视图":"点击任意发光绿色节点直接对话");
   };
   hubWrap.MouseLeave+=(s,e)=>{hoverHub=false;HideMapTooltip();};
   hubWrap.MouseLeftButtonDown+=(s,e)=>{if(mapFocusKey!=""){e.Handled=true;SetMapFocus("");}};
   Canvas.SetLeft(hubWrap,cachedCx-62*cachedHubScale);Canvas.SetTop(hubWrap,cachedCy-62*cachedHubScale);
   canvas.Children.Add(hubWrap);

   // 4. Members, Spokes, Luminous Node Orbs, and De-overlapped Side Labels
   var labelBoxes=new List<LabelBox>();
   var textShadow=new DropShadowEffect{Color=ParseHex("#05070C"),BlurRadius=6,ShadowDepth=0,Opacity=0.95};

   for(int i=0;i<cachedGeo.Count;i++){
    var it=cachedGeo[i];
    Point mp=cachedMemberPos[it.Key];
    double ms=cachedMemberScale[it.Key];
    bool memHot=hoverMemberKey==it.Key||mapFocusKey==it.Key;
    bool memDim=(anyHighlight&&!hoverHub&&hoverMemberKey!=it.Key)||(mapFocusKey!=""&&mapFocusKey!=it.Key);
    double memOpacity=memDim?(mapFocusKey!=""?0.42:0.30):1.0;
    bool showAllMemberLabels=(mapFocusKey==it.Key&&W>=480)||(hoverMemberKey==it.Key)||(mapFocusKey==""&&ms>=0.86&&W>=800);

    // Spokes + Nodes
    for(int j=0;j<it.Nodes.Count;j++){
     var nr=it.Nodes[j];
     var n=nr.Raw;
     Point np=cachedNodePos[it.Key+":"+j];
     string nRef=it.Key+":"+j;
     string kind=Data.Text(n,"kind"),status=Data.Text(n,"status"),nid=Data.Text(n,"id"),rawName=Data.Text(n,"name");
     bool redacted=Data.Flag(n,"redacted"),working=NodeWorking(n);
     string displayName=redacted?(kind=="device"?"电脑":"私有智能体"):(rawName==""?(kind=="device"?"电脑":"智能体"):rawName);
     bool chatReady=kind=="agent"&&!redacted&&Data.Flag(n,"receive_ready")&&status=="ready";
     bool isSelected=!String.IsNullOrEmpty(nid)&&nid==selectedAgentId;
     if(isSelected&&activeChatBusy)working=true;
     bool searchHit=mapSearch!=""&&!redacted&&displayName.IndexOf(mapSearch,StringComparison.OrdinalIgnoreCase)>=0;
     bool nodeHot=hoverNodeRef==nRef||isSelected||searchHit;
     double nodeOpacity=mapSearch!=""&&!searchHit?memOpacity*0.35:memOpacity;
     string nodeTag="node:"+(nid!=""?nid:nRef);
     if(searchHit){searchMatches++;if(firstSearchTag=="")firstSearchTag=nodeTag;}
     string tone=isSelected&&activeChatBusy?"busy":NodeTone(n);
     string colorHex=ToneHex(tone,redacted);

     // Spoke line
     double spokeOp=nodeHot?0.95:(memHot?0.72:(chatReady?0.58:0.32))*memOpacity;
     var spoke=new Line{
      X1=mp.X,Y1=mp.Y,X2=np.X,Y2=np.Y,
      Stroke=Brush(nodeHot?"#D6FFF6":colorHex),
      StrokeThickness=nodeHot||isSelected?1.9:(chatReady?1.35:1.0),
      Opacity=spokeOp,IsHitTestVisible=false
     };
     if(memHot&&tone=="ok"&&!nodeHot)spoke.StrokeDashArray=new DoubleCollection{3,4};
     canvas.Children.Add(spoke);

     // Luminous Orb Button (30x30 hit target)
     var btn=BuildOrbButton(displayName,kind,status,working,chatReady,isSelected,nodeHot,redacted,colorHex,nodeOpacity);
     btn.Tag=nodeTag;
     string a11yStatus=redacted?"私有节点":StatusChinese(status,working);
     string ownerLabel=it.IsMe?"我接入的":it.Name;
     string tipMeta=String.Format("{0} · {1} · {2}",ExecutorLabel(n),StatusChinese(status,working),ownerLabel);
     string tipHint=redacted?"私有节点，仅所有者可见详情":(chatReady?"点击直接对话办事":(kind=="device"?"已连接电脑（发起端，不接收对话）":"当前不可对话，等待设备上线就绪"));

     string capMKey=it.Key,capNRef=nRef,capTitle=displayName,capMeta=tipMeta,capHint=tipHint;
     bool capChat=chatReady,capRedacted=redacted;
     var capNode=n;
     string capStatus=status,capKind=kind;

     btn.MouseEnter+=(s,e)=>{
      hoverMemberKey=capMKey;hoverNodeRef=capNRef;hoverHub=false;
      ShowMapTooltip(capTitle,capMeta,capChat?"支持实时步骤与原生会话复用":"",capHint);
     };
     btn.MouseLeave+=(s,e)=>{
      if(hoverNodeRef==capNRef){hoverNodeRef="";hoverMemberKey="";HideMapTooltip();}
     };

     if(it.IsMe&&!capRedacted&&nid!=""){
      // Deleting devices/agents is only offered via the portal; the desktop node token never gets delete power.
      var manageMenu=new ContextMenu();
      var manageItem=new MenuItem{Header="在门户中管理 / 删除"};
      manageItem.Click+=(s,e)=>OpenPortalManage();
      manageMenu.Items.Add(manageItem);
      btn.ContextMenu=manageMenu;
      capHint+=" · 右键可在门户中管理 / 删除";
     }
     if(!capRedacted&&nid!=""){
      AutomationProperties.SetName(btn,"节点 "+displayName+"，"+a11yStatus);
      btn.Click+=(s,e)=>{
       if(capChat){
        Point mePt=cachedMemberPos.ContainsKey(capMKey)?cachedMemberPos[capMKey]:new Point(cachedCx,cachedCy);
        SpawnSpark(new CurveGeom{X0=mePt.X,Y0=mePt.Y,Cx=(mePt.X+np.X)*0.5,Cy=(mePt.Y+np.Y)*0.5,X1=np.X,Y1=np.Y},ParseHex("#38E8C6"),1.4,2.0,1.0,0.0);
        RenderSparkCanvas();
        OpenMapAgent(capNode,false);
       }else if(capKind=="device"){
        Notice(String.Format("「{0}」是已连接的电脑（用于发起协作），本身不接收对话；请点击发光的绿色智能体开始对话。",capTitle));
       }else{
        Notice(String.Format("「{0}」当前{1}，上线就绪后即可点击直接对话。",capTitle,StatusChinese(capStatus,false)),true);
       }
      };
     }else{
      AutomationProperties.SetName(btn,"节点 "+displayName+"，"+a11yStatus);
      btn.Click+=(s,e)=>Notice("这是其他成员未公开的私有节点，仅所有者本人可查看和调用。");
     }

     Canvas.SetLeft(btn,np.X-15);Canvas.SetTop(btn,np.Y-15);
     canvas.Children.Add(btn);

     // Smart side-anchored non-overlapping typography
     bool showLabel=chatReady||working||isSelected||nodeHot||(showAllMemberLabels&&(!redacted||mapFocusKey==it.Key));
     if(showLabel){
      bool rightSide=nr.Rx>=0;
      var lblStack=new StackPanel{IsHitTestVisible=false,Opacity=memOpacity,Effect=textShadow};
      var titleTb=new TextBlock{
       Text=ClipText(displayName,13),
       FontSize=isSelected||nodeHot?12.5:11.5,
       FontWeight=(chatReady||isSelected)?FontWeights.SemiBold:FontWeights.Normal,
       Foreground=Brush(isSelected?"#FFB088":(chatReady?"#F1F5F9":(redacted?"#64748B":"#CBD5E1"))),
       TextAlignment=rightSide?TextAlignment.Left:TextAlignment.Right,
       TextWrapping=TextWrapping.NoWrap
      };
      lblStack.Children.Add(titleTb);
      if(mapFocusKey==it.Key||nodeHot||isSelected){
       string subText=String.Format("{0} · {1}",ExecutorLabel(n),StatusChinese(status,working));
       if(isSelected&&activeChatBusy&&currentThread!=null){
        var cp=Data.Child(currentThread,"progress");
        var ca=cp!=null?Data.Child(cp,"activity"):null;
        string liveLbl=ca!=null?Data.Text(ca,"label"):(cp!=null?Data.Text(cp,"label"):"");
        if(liveLbl!="")subText="⚡ "+ClipText(liveLbl,13);
       }
       lblStack.Children.Add(new TextBlock{
        Text=subText,
        FontSize=10,
        Foreground=Brush(isSelected&&activeChatBusy?"#B794FF":(chatReady?"#38E8C6":"#7F8A9E")),
        TextAlignment=rightSide?TextAlignment.Left:TextAlignment.Right,
        TextWrapping=TextWrapping.NoWrap,
        Margin=new Thickness(0,1,0,0)
       });
      }
      lblStack.Measure(new Size(220,80));
      double lw=Math.Max(36,lblStack.DesiredSize.Width),lh=Math.Max(16,lblStack.DesiredSize.Height);
      double lx=rightSide?(np.X+13.0):(np.X-13.0-lw);
      lx=Clamp(lx,8.0,Math.Max(12.0,W-lw-8.0));
      double ly=Clamp(np.Y-lh*0.5,42.0,Math.Max(46.0,H-lh-28.0));
      labelBoxes.Add(new LabelBox{El=lblStack,X=lx,Y=ly,W=lw,H=lh,RightSide=rightSide});
     }
    }

    // Member Head Circle (mhead)
    double rM=15.0+9.0*ms;
    double headBox=(rM+8.0)*2.0;
    var headGrid=new Grid{Width=headBox,Height=headBox,Opacity=memOpacity,Cursor=Cursors.Hand};
    headGrid.Children.Add(new Ellipse{
     Width=(rM+5)*2,Height=(rM+5)*2,
     Stroke=Brush(memHot?"#FF9154":"#4094A3B8"),
     StrokeThickness=memHot?1.4:1.0,
     StrokeDashArray=memHot?new DoubleCollection{6,4}:new DoubleCollection{2,4},
     HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center,IsHitTestVisible=false
    });
    string mStroke=it.IsMe?"#B8FFBEA0":(it.Tone=="ok"?"#38E8C6":(it.Tone=="warn"?"#FFB547":"#4B5565"));
    var mCore=new Border{
     Width=rM*2,Height=rM*2,CornerRadius=new CornerRadius(rM),
     Background=it.IsMe?(Brush)MakeCoralHubBrush():Brush("#131A26"),
     BorderBrush=Brush(mStroke),BorderThickness=new Thickness(it.IsMe||memHot?1.8:1.5),
     HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center
    };
    if(it.IsMe||memHot){
     mCore.Effect=new DropShadowEffect{Color=ParseHex(it.IsMe?"#FF5B36":"#38E8C6"),BlurRadius=14,ShadowDepth=0,Opacity=0.45};
    }
    mCore.Child=new TextBlock{
     Text=InitialText(it.Name),
     FontSize=Clamp(11.0+5.5*ms,11.0,18.0),
     FontWeight=FontWeights.Bold,
     Foreground=Brush("#FFF5EE"),
     HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center
    };
    headGrid.Children.Add(mCore);

    var mBtnTpl=new ControlTemplate(typeof(Button));
    mBtnTpl.VisualTree=new FrameworkElementFactory(typeof(ContentPresenter));
    var mBtn=new Button{Template=mBtnTpl,Content=headGrid,Background=Brushes.Transparent,BorderThickness=new Thickness(0),Padding=new Thickness(0),MinHeight=0};
    AutomationProperties.SetName(mBtn,"成员 "+it.Name);
    mBtn.Tag="member:"+it.Key;

    string mCapKey=it.Key,mCapName=it.Name+(it.IsMe?" · 我":"");
    int mAg=0,mDev=0,mOn=0;
    for(int j=0;j<it.Nodes.Count;j++){
     var n=it.Nodes[j].Raw;
     if(Data.Text(n,"kind")=="agent")mAg++;else mDev++;
     if(Data.Text(n,"status")=="ready")mOn++;
    }
    string mStats=String.Format("{0} 个智能体 · {1} 台电脑 · {2} 个在线",mAg,mDev,mOn);
    mBtn.MouseEnter+=(s,e)=>{
     hoverMemberKey=mCapKey;hoverNodeRef="";hoverHub=false;
     ShowMapTooltip(mCapName,mStats,"",mapFocusKey==mCapKey?"点击返回全部成员视图":"点击只看 TA 的节点布局");
    };
    mBtn.MouseLeave+=(s,e)=>{
     if(hoverMemberKey==mCapKey&&hoverNodeRef==""){hoverMemberKey="";HideMapTooltip();}
    };
    mBtn.Click+=(s,e)=>SetMapFocus(mapFocusKey==mCapKey?"":mCapKey);

    Canvas.SetLeft(mBtn,mp.X-headBox*0.5);Canvas.SetTop(mBtn,mp.Y-headBox*0.5);
    canvas.Children.Add(mBtn);

    // Member Name Caption
    var mCaption=new TextBlock{
     Text=ClipText(it.Name,10)+(it.IsMe?" · 我":""),
     FontSize=ms<0.55?11.0:12.5,
     FontWeight=it.IsMe||memHot?FontWeights.SemiBold:FontWeights.Medium,
     Foreground=Brush(ms<0.55?"#94A3B8":"#E9EDF4"),
     TextWrapping=TextWrapping.NoWrap,
     Opacity=memOpacity,
     Effect=textShadow,
     IsHitTestVisible=false
    };
    mCaption.Measure(new Size(200,40));
    double mw=mCaption.DesiredSize.Width,mh=Math.Max(16,mCaption.DesiredSize.Height);
    double mcx=Clamp(mp.X-mw*0.5,6.0,Math.Max(10.0,W-mw-6.0));
    double mcy=Clamp(mp.Y+rM+5.0,20.0,Math.Max(24.0,H-28.0));
    Canvas.SetLeft(mCaption,mcx);
    Canvas.SetTop(mCaption,mcy);
    canvas.Children.Add(mCaption);
    labelBoxes.Add(new LabelBox{El=null,X=mcx,Y=mcy,W=mw,H=mh,Fixed=true});
   }

   // De-overlap visible node labels gently along Y so neighboring labels never collide
   DeoverlapLabels(labelBoxes,H);
   for(int i=0;i<labelBoxes.Count;i++){
    var lb=labelBoxes[i];
    if(lb.El==null)continue;
    Canvas.SetLeft(lb.El,lb.X);Canvas.SetTop(lb.El,lb.Y);
    canvas.Children.Add(lb.El);
   }

   if(mapSearch!="")Find<TextBlock>("GraphSummary").Text+=searchMatches>0?String.Format(" · 匹配 {0} 个节点",searchMatches):" · 没有匹配的节点";
   if(refocusTag!=null){
    foreach(UIElement child in canvas.Children){
     var fe=child as FrameworkElement;
     if(fe!=null&&refocusTag.Equals(fe.Tag)){
      var target=fe;
      window.Dispatcher.BeginInvoke(DispatcherPriority.Input,new Action(()=>{if(target.IsVisible)target.Focus();}));
      break;
     }
    }
   }
   // Seed deterministic live spark on initial draw so live links visibly glow
   if(cachedLiveCurves.Count>0&&activeSparks.Count==0){
    SpawnSpark(cachedLiveCurves[0],ParseHex("#38E8C6"),0.65,1.9,0.92,testing?0.58:0.08);
   }
   RenderSparkCanvas();
  }

  static void DeoverlapLabels(List<LabelBox> boxes,double H){
   boxes.Sort((a,b)=>a.Y.CompareTo(b.Y));
   for(int pass=0;pass<5;pass++){
    for(int i=0;i<boxes.Count;i++){
     for(int j=i+1;j<boxes.Count;j++){
      var a=boxes[i];var b=boxes[j];
      if(a.Fixed&&b.Fixed)continue;
      bool xOverlap=a.X<b.X+b.W+6.0&&a.X+a.W+6.0>b.X;
      if(!xOverlap)continue;
      double minGap=Math.Max(a.H,b.H)+2.0;
      double dy=b.Y-a.Y;
      if(dy<minGap){
       double need=minGap-dy;
       if(a.Fixed){
        b.Y=Clamp(b.Y+need,40.0,Math.Max(44.0,H-b.H-26.0));
       }else if(b.Fixed){
        a.Y=Clamp(a.Y-need,40.0,Math.Max(44.0,H-a.H-26.0));
       }else{
        double push=need*0.5;
        a.Y=Clamp(a.Y-push,40.0,Math.Max(44.0,H-a.H-26.0));
        b.Y=Clamp(b.Y+push,40.0,Math.Max(44.0,H-b.H-26.0));
       }
      }
     }
    }
   }
  }

  Button BuildOrbButton(string name,string kind,string status,bool working,bool chatReady,bool selected,bool hot,bool redacted,string colorHex,double opacity){
   var grid=new Grid{Width=30,Height=30,Background=Brushes.Transparent,Opacity=opacity};
   Color c=ParseHex(colorHex);
   // Non-colour status cues: offline = hollow core + dashed ring, pending = "!" badge, working = "⋯" badge.
   string statusCn=StatusChinese(status,working);
   bool offline=!redacted&&statusCn=="离线";
   bool pending=!redacted&&!working&&(statusCn=="待授权"||statusCn=="待就绪"||statusCn=="连接中");
   double coreD=chatReady||working||selected?12.0:(kind=="device"?8.5:9.5);
   if(redacted)coreD=7.5;
   if(hot||selected)coreD+=2.5;
   double haloD=coreD+10.0;

   // Soft outer halo
   if(chatReady||working||selected||hot){
    grid.Children.Add(new Ellipse{
     Width=haloD,Height=haloD,
     Fill=Solid(Color.FromArgb((byte)(selected?72:(hot?62:38)),selected?(byte)255:c.R,selected?(byte)91:c.G,selected?(byte)54:c.B)),
     Stroke=Solid(Color.FromArgb((byte)(selected?220:(hot?180:95)),selected?(byte)255:c.R,selected?(byte)145:c.G,selected?(byte)84:c.B)),
     StrokeThickness=selected?1.6:1.1,
     HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center,IsHitTestVisible=false
    });
   }else{
    var ring=new Ellipse{
     Width=coreD+6.0,Height=coreD+6.0,
     Stroke=Solid(Color.FromArgb((byte)(redacted?36:(offline?140:64)),c.R,c.G,c.B)),
     StrokeThickness=1.0,
     HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center,IsHitTestVisible=false
    };
    if(offline)ring.StrokeDashArray=new DoubleCollection{2,2};
    grid.Children.Add(ring);
   }

   // Jewel core orb
   var core=new Ellipse{
    Width=coreD,Height=coreD,
    Fill=offline?Brushes.Transparent:Solid(redacted?Color.FromArgb(140,c.R,c.G,c.B):c),
    Stroke=offline?Solid(Color.FromArgb(230,c.R,c.G,c.B)):Brush(selected||hot?"#FFFFFF":"#22FFFFFF"),
    StrokeThickness=offline?1.6:(selected||hot?1.6:0.8),
    HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center,IsHitTestVisible=false
   };
   if(chatReady||working||selected){
    core.Effect=new DropShadowEffect{Color=selected?ParseHex("#FF5B36"):c,BlurRadius=12,ShadowDepth=0,Opacity=0.75};
   }
   grid.Children.Add(core);
   if(pending||working){
    grid.Children.Add(new TextBlock{
     Text=working?"⋯":"!",FontSize=9,FontWeight=FontWeights.Bold,
     Foreground=Brush(working?"#E9D5FF":"#FFE4B5"),
     HorizontalAlignment=HorizontalAlignment.Right,VerticalAlignment=VerticalAlignment.Top,
     Margin=new Thickness(0,0,1,0),IsHitTestVisible=false,Effect=null
    });
   }

   var tpl=new ControlTemplate(typeof(Button));
   tpl.VisualTree=new FrameworkElementFactory(typeof(ContentPresenter));
   return new Button{
    Template=tpl,Content=grid,Padding=new Thickness(0),MinHeight=0,
    BorderThickness=new Thickness(0),Background=Brushes.Transparent,
    Cursor=chatReady?Cursors.Hand:Cursors.Arrow
   };
  }

  void OpenMapAgent(Dictionary<string,object> node,bool newThread){
   string aid=Data.Text(node,"id");
   if(String.IsNullOrEmpty(aid))return;
   Find<TextBlock>("ChatAgentName").Text=Data.Text(node,"name");
   Find<TextBlock>("ChatAgentMeta").Text=String.Format("{0} · 直接对话 · 在线",ExecutorLabel(node));
   var _=OpenAgentById(aid,newThread,null);
  }

  static string EffortChinese(string eff){
   switch(eff){
    case "auto":return "自动";
    case "low":return "快速";
    case "medium":return "均衡";
    case "high":return "深度";
    case "xhigh":return "超强";
    case "max":return "极限";
    default:return eff??"";
   }
  }

  void RenderModelSelector(string agentId){
   var bar=Find<Border>("ChatModelBar");
   var effPanel=Find<StackPanel>("ChatEffortList");
   var wsChoices=Find<WrapPanel>("ChatWorkspaceChoices");
   var profChoices=Find<WrapPanel>("ChatProfileChoices");
   var choices=Find<WrapPanel>("ChatModelChoices");
   var wsBtn=Find<Button>("ChatWorkspaceBtn");
   var profBtn=Find<Button>("ChatProfileBtn");
   effPanel.Children.Clear();
   wsChoices.Children.Clear();
   profChoices.Children.Clear();
   choices.Children.Clear();
   wsChoices.Visibility=Visibility.Collapsed;
   profChoices.Visibility=Visibility.Collapsed;
   choices.Visibility=Visibility.Collapsed;

   Dictionary<string,object> agentNode=null;
   if(currentGraph!=null){
    foreach(var m in Data.Rows(currentGraph,"members"))foreach(var n in Data.Rows(m,"nodes"))if(Data.Text(n,"id")==agentId){agentNode=n;break;}
   }
   var caps=agentNode!=null?Data.Child(agentNode,"capabilities"):null;
   var modelsCfg=caps!=null?Data.Child(caps,"models"):null;
   var profiles=new List<Dictionary<string,object>>();
   if(caps!=null)foreach(var prow in Data.Rows(caps,"profiles"))profiles.Add(prow);
   var workspaces=new List<Dictionary<string,object>>();
   if(caps!=null)foreach(var wrow in Data.Rows(caps,"workspaces"))workspaces.Add(wrow);
   string execKind=agentNode!=null?Data.Text(agentNode,"executor"):"";
   if(modelsCfg==null&&profiles.Count==0&&workspaces.Count==0&&execKind!="codex"){
    wsBtn.Visibility=Visibility.Collapsed;
    profBtn.Visibility=Visibility.Collapsed;
    bar.Visibility=Visibility.Collapsed;
    return;
   }

   string curProf=agentProfilePref.ContainsKey(agentId)?agentProfilePref[agentId]:"";
   Dictionary<string,object> activeProf=null;
   for(int i=0;i<profiles.Count;i++){
    bool pAuth=!profiles[i].ContainsKey("auth_ready")||Data.Flag(profiles[i],"auth_ready");
    if(pAuth&&Data.Text(profiles[i],"id")==curProf){activeProf=profiles[i];break;}
   }
   if(activeProf==null&&curProf!=""){curProf="";agentProfilePref[agentId]="";}
   if(activeProf!=null&&Data.Child(activeProf,"models")!=null)modelsCfg=Data.Child(activeProf,"models");

   string curWs=agentWorkspacePref.ContainsKey(agentId)?agentWorkspacePref[agentId]:"";
   Dictionary<string,object> activeWs=null,defWs=null;
   for(int i=0;i<workspaces.Count;i++){
    if(defWs==null||Data.Flag(workspaces[i],"is_default"))defWs=workspaces[i];
    if(Data.Text(workspaces[i],"id")==curWs)activeWs=workspaces[i];
   }
   if(activeWs==null&&curWs!=""){curWs="";agentWorkspacePref[agentId]="";}
   if(workspaces.Count>0){
    string profWsName=activeProf!=null?Data.Text(activeProf,"workspace_name"):"";
    string defWsName=profWsName!=""?profWsName:(defWs!=null?Data.Text(defWs,"name"):"");
    string wLbl=activeWs!=null?ClipText(Data.Text(activeWs,"name"),14):(defWsName!=""?"默认 ("+ClipText(defWsName,11)+")":"默认");
    wsBtn.Content="📁 目录: "+wLbl+" ▾";
    wsBtn.Visibility=Visibility.Visible;
    wsChoices.Children.Add(MakeWorkspaceChip(defWsName!=""?"默认 ("+defWsName+")":"默认工作目录","",curWs=="",agentId,defWs!=null?Data.Text(defWs,"path_hint"):""));
    for(int i=0;i<workspaces.Count;i++){
     string wid=Data.Text(workspaces[i],"id"),wnm=Data.Text(workspaces[i],"name"),whint=Data.Text(workspaces[i],"path_hint");
     if(wid=="")continue;
     string chipLbl=(wnm==""?wid:wnm)+((Data.Flag(workspaces[i],"auto_discovered")||Data.Flag(workspaces[i],"discovered"))?" · 子项目":"");
     wsChoices.Children.Add(MakeWorkspaceChip(chipLbl,wid,curWs==wid,agentId,whint));
    }
   }else{
    wsBtn.Visibility=Visibility.Collapsed;
   }

   if(profiles.Count>0){
    string pLbl=activeProf==null?"默认":ClipText(Data.Text(activeProf,"name"),12);
    profBtn.Content="角色: "+pLbl+" ▾";
    profBtn.Visibility=Visibility.Visible;
    profChoices.Children.Add(MakeProfileChip("默认 ("+ExecutorLabel(agentNode)+")","",curProf=="",agentId,true,""));
    for(int i=0;i<profiles.Count;i++){
     string pid=Data.Text(profiles[i],"id"),pnm=Data.Text(profiles[i],"name"),pHint=Data.Text(profiles[i],"auth_hint");
     bool pAuth=!profiles[i].ContainsKey("auth_ready")||Data.Flag(profiles[i],"auth_ready");
     if(pid=="")continue;
     string chipLbl=(pnm==""?pid:pnm)+(pAuth?"":" (待登录)");
     profChoices.Children.Add(MakeProfileChip(chipLbl,pid,pAuth&&curProf==pid,agentId,pAuth,pHint));
    }
   }else{
    profBtn.Visibility=Visibility.Collapsed;
   }

   string defModel=activeProf!=null&&Data.Text(activeProf,"default_model")!=""?Data.Text(activeProf,"default_model"):(modelsCfg!=null?Data.Text(modelsCfg,"default_model"):"");
   string defEffort="auto";
   var avail=new List<Dictionary<string,object>>();
   if(modelsCfg!=null)foreach(var row in Data.Rows(modelsCfg,"available"))avail.Add(row);

   string curModel=agentModelPref.ContainsKey(agentId)?agentModelPref[agentId]:"";
   string curEffort=agentEffortPref.ContainsKey(agentId)?agentEffortPref[agentId]:defEffort;
   agentModelPref[agentId]=curModel;
   agentEffortPref[agentId]=curEffort;

   string curLabel=curModel==""?(defModel==""?"默认":"默认 ("+ClipText(defModel,14)+")"):ClipText(curModel,16);
   Find<Button>("ChatModelBtn").Content="模型: "+curLabel+(avail.Count>0?" ▾":"");
   Find<Button>("ChatModelBtn").IsEnabled=avail.Count>0;

   if(avail.Count>0){
    var defChip=MakeModelChip("默认"+(defModel==""?"":" ("+defModel+")"),"",curModel=="",agentId);
    choices.Children.Add(defChip);
    for(int i=0;i<avail.Count;i++){
     string mid=Data.Text(avail[i],"id"),mlbl=Data.Text(avail[i],"label");
     if(mid=="")continue;
     choices.Children.Add(MakeModelChip(mlbl==""?mid:mlbl,mid,curModel==mid,agentId));
    }
   }

   string[] effs=new[]{"auto","low","medium","high","xhigh"};
   for(int i=0;i<effs.Length;i++){
    string eff=effs[i];
    bool active=curEffort==eff;
    var eb=new Button{
     Content=EffortChinese(eff),
     Padding=new Thickness(8,2,8,2),MinHeight=23,FontSize=11,
     Margin=new Thickness(4,0,0,0),
     Background=Brush(active?"#2A1C20":"#111724"),
     BorderBrush=Brush(active?"#FF7452":"#283246"),
     Foreground=Brush(active?"#FFB088":"#94A3B8")
    };
    System.Windows.Automation.AutomationProperties.SetName(eb,"推理 "+EffortChinese(eff));
    string capEff=eff,capAid=agentId;
    eb.Click+=(s,e)=>{agentEffortPref[capAid]=capEff;RenderModelSelector(capAid);};
    effPanel.Children.Add(eb);
   }
   bar.Visibility=Visibility.Visible;
  }

  Button MakeWorkspaceChip(string label,string wsId,bool active,string agentId,string pathHint){
   var b=new Button{
    Content=wsId==""?label:"📁 "+label,
    ToolTip=pathHint==""?null:pathHint,
    Padding=new Thickness(9,3,9,3),MinHeight=24,FontSize=11,
    Margin=new Thickness(0,0,6,5),
    Background=Brush(active?"#192A2B":"#121826"),
    BorderBrush=Brush(active?"#38E8C6":"#283246"),
    Foreground=Brush(active?"#38E8C6":"#CBD5E1")
   };
   System.Windows.Automation.AutomationProperties.SetName(b,"目录 "+label);
   string capWid=wsId,capAid=agentId;
   b.Click+=(s,e)=>{agentWorkspacePref[capAid]=capWid;RenderModelSelector(capAid);};
   return b;
  }

  Button MakeProfileChip(string label,string profId,bool active,string agentId,bool authReady,string authHint){
   var b=new Button{
    Content=label,
    IsEnabled=authReady,
    ToolTip=authReady?null:(authHint==""?"该智能体软件尚未在对端完成登录":authHint),
    Padding=new Thickness(9,3,9,3),MinHeight=24,FontSize=11,
    Margin=new Thickness(0,0,6,5),
    Background=Brush(active?"#192A2B":"#121826"),
    BorderBrush=Brush(active?"#38E8C6":"#283246"),
    Foreground=Brush(!authReady?"#64748B":(active?"#38E8C6":"#CBD5E1"))
   };
   System.Windows.Automation.AutomationProperties.SetName(b,"角色 "+label);
   string capPid=profId,capAid=agentId;
   b.Click+=(s,e)=>{agentProfilePref[capAid]=capPid;agentModelPref[capAid]="";RenderModelSelector(capAid);};
   return b;
  }

  Button MakeModelChip(string label,string modelId,bool active,string agentId){
   var b=new Button{
    Content=label,
    Padding=new Thickness(9,3,9,3),MinHeight=24,FontSize=11,
    Margin=new Thickness(0,0,6,5),
    Background=Brush(active?"#2A1C20":"#121826"),
    BorderBrush=Brush(active?"#FF7452":"#283246"),
    Foreground=Brush(active?"#FFB088":"#CBD5E1")
   };
   string capMid=modelId,capAid=agentId;
   b.Click+=(s,e)=>{agentModelPref[capAid]=capMid;RenderModelSelector(capAid);};
   return b;
  }

  public async Task<bool> OpenAgentById(string agentId,bool newThread,string targetConvId=null){
   if(agentId!=selectedAgentId||newThread||!String.IsNullOrEmpty(targetConvId)){chatStatusError="";lastFailedSend=null;Find<Button>("ChatRetry").Visibility=Visibility.Collapsed;}
   forceChatScroll=true;
   selectedAgentId=agentId;
   if(currentGraph!=null){
    foreach(var m in Data.Rows(currentGraph,"members"))foreach(var n in Data.Rows(m,"nodes"))if(Data.Text(n,"id")==agentId){
     string nm=Data.Text(n,"name");if(nm!="")Find<TextBlock>("ChatAgentName").Text=nm;
    }
   }
   Find<ColumnDefinition>("SplitterColumn").Width=new GridLength(14);
   Find<GridSplitter>("ChatSplitter").Visibility=Visibility.Visible;
   Find<Button>("ChatExpand").Content=chatWideMode?"还原":"宽屏";
   ApplyChatColumnWidth();
   Find<Border>("ChatPanel").Visibility=Visibility.Visible;
   RenderModelSelector(agentId);
   if(currentGraph!=null)DrawGraphCanvas();
   Find<TextBlock>("ChatStatusText").Text="正在同步对话上下文…";
   try{
    var req=new Dictionary<string,object>{{"action","portal.open_agent_chat"},{"agent_id",agentId},{"new_thread",newThread}};
    if(!String.IsNullOrEmpty(targetConvId))req["conversation_id"]=targetConvId;
    var res=await ExchangeBg(req);
     if(!Data.Flag(res,"ok")){
      string msg=Data.Text(res,"message");
      SetChatError(msg==""?"加载对话未成功，可点「刷新」重试。":msg);
      return false;
     }
    agentConversations.Clear();
    foreach(var c in Data.Rows(res,"conversations"))agentConversations.Add(c);
    var thread=Data.Child(res,"thread");
    chatStatusError="";
    if(thread!=null){
     selectedConvId=Data.Text(thread,"id");
     RenderThreadSelector();
     RenderChatThread(thread);
     SyncChatTimer(thread);
    }
    Find<TextBox>("ChatInput").Focus();
    return true;
   }catch(Exception ex){
    DesktopLog.Write("portal.open_agent_chat",ex);
    SetChatError("加载对话失败，请检查网络后点「刷新」重试。");
    return false;
   }
  }

  void RenderThreadSelector(){
   var bar=Find<Border>("ChatThreadBar");
   var list=Find<StackPanel>("ChatThreadList");
   list.Children.Clear();
   if(agentConversations.Count<=1){
    bar.Visibility=Visibility.Collapsed;
    return;
   }
   int maxShow=Math.Min(6,agentConversations.Count);
   for(int i=0;i<maxShow;i++){
    var c=agentConversations[i];
    string cid=Data.Text(c,"id"),st=Data.Text(c,"state");
    bool active=cid==selectedConvId;
    string label=String.Format("#{0} {1}",i+1,ThreadStateLabel(st));
    var pill=new Button{
     Content=label,
     Padding=new Thickness(9,3,9,3),MinHeight=24,FontSize=11,
     Margin=new Thickness(0,0,6,0),
     Background=Brush(active?"#271E26":"#121826"),
     BorderBrush=Brush(active?"#FF7452":"#283246"),
     Foreground=Brush(active?"#FFB088":"#94A3B8")
    };
    string capCid=cid,capAid=selectedAgentId;
    pill.Click+=(s,e)=>{if(!active&&capAid!=""){var _=OpenAgentById(capAid,false,capCid);}};
    list.Children.Add(pill);
   }
   bar.Visibility=Visibility.Visible;
  }

  static string ThreadStateLabel(string st){
   switch(st){
    case "working":case "running":case "submitted":case "sending":return "进行中";
    case "completed":return "已完成";
    case "canceled":case "cancelled":return "已取消";
    case "failed":return "未完成";
    default:return "就绪";
   }
  }
  static string MessageStateChinese(string mState,bool isUser){
   switch(mState){
    case "completed":return isUser?"已发送":"";
    case "sending":case "submitted":return "正在发送";
    case "working":case "running":return "处理中";
    case "queued":return "排队中";
    case "canceled":case "cancelled":return "已取消";
    case "canceling":return "正在停止";
    case "failed":return "未完成";
    case "unknown":case "unverified":return "状态待核实";
    default:return "";
   }
  }

  async Task<bool> PollCurrentChat(bool report){
   if(chatFetching||selectedConvId=="")return false;
   chatFetching=true;
   try{
    var res=await ExchangeBg(new Dictionary<string,object>{{"action","portal.conversation"},{"conversation_id",selectedConvId}});
    if(Data.Flag(res,"ok")){
     var thread=Data.Child(res,"thread");
     if(thread!=null&&Data.Text(thread,"id")==selectedConvId){
      RenderChatThread(thread);
      SyncChatTimer(thread);
     }
     return true;
    }
    if(report){string msg=Data.Text(res,"message");SetChatError("刷新对话未成功"+(msg==""?"":"："+msg)+"。");}
    return false;
   }catch(Exception ex){
    if(report){DesktopLog.Write("portal.conversation",ex);SetChatError("暂时无法刷新对话，请检查网络后再点「刷新」。");}
    return false;
   }
   finally{chatFetching=false;}
  }

  async Task<bool> RefreshChat(){
   if(selectedAgentId=="")return false;
   if(selectedConvId=="")return await OpenAgentById(selectedAgentId,false,null);
   if(chatFetching){Find<TextBlock>("ChatStatusText").Text="正在同步对话，请稍候…";return false;}
   chatStatusError="";
   Find<TextBlock>("ChatStatusText").Text="正在刷新对话…";
   bool ok=await PollCurrentChat(true);
   if(ok)Find<TextBlock>("ChatStatusText").Text="已刷新，当前显示的是最新对话内容。"+(lastFailedSend!=null?"如上一条消息未出现，可点「重试发送」。":"");
   return ok;
  }

  static bool IsThreadBusy(string state){
   return state=="sending"||state=="submitted"||state=="working"||state=="running"||state=="unknown"||state=="unverified";
  }
  static bool IsThreadQueueable(string state){
   return state=="sending"||state=="submitted"||state=="working"||state=="running";
  }

  void SyncChatTimer(Dictionary<string,object> thread){
   if(chatTimer==null||testing)return;
   string st=Data.Text(thread,"state");
   bool hasQueue=false;
   foreach(var q in Data.Rows(thread,"queued_messages")){hasQueue=true;break;}
   if(IsThreadBusy(st)||hasQueue){if(!chatTimer.IsEnabled)chatTimer.Start();}
   else{if(chatTimer.IsEnabled)chatTimer.Stop();}
  }

  // Chat rendering keeps one element per message id and only swaps elements whose content changed,
  // so open Expanders, text selections and "已复制" labels survive the 750 ms poll.
  readonly Dictionary<string,FrameworkElement> chatItemCache=new Dictionary<string,FrameworkElement>();
  readonly Dictionary<string,string> chatItemSig=new Dictionary<string,string>();
  string chatCacheConvId="",chatStatusError="";
  bool forceChatScroll,lastFailedSendUnconfirmed;
  Dictionary<string,object> lastFailedSend;

  void ResetChatRenderCache(){
   chatItemCache.Clear();chatItemSig.Clear();chatCacheConvId="";lastRenderedChatKey="";
   chatStatusError="";lastFailedSend=null;lastFailedSendUnconfirmed=false;
   Find<StackPanel>("ChatMessages").Children.Clear();
   Find<Button>("ChatRetry").Visibility=Visibility.Collapsed;
  }

  void SetChatError(string message){
   chatStatusError=message??"";
   Find<TextBlock>("ChatStatusText").Text=chatStatusError;
  }

  FrameworkElement ChatItem(string key,string sig,Func<FrameworkElement> build){
   FrameworkElement el;string old;
   if(chatItemCache.TryGetValue(key,out el)&&chatItemSig.TryGetValue(key,out old)&&old==sig)return el;
   el=build();
   chatItemCache[key]=el;chatItemSig[key]=sig;
   return el;
  }

  void UpdateChatControls(string st){
   bool queueMode=IsThreadQueueable(st);
   Find<Button>("ChatSend").Content=queueMode?"加入队列":"发送";
   Find<Button>("ChatSend").IsEnabled=!chatSending&&(!IsThreadBusy(st)||queueMode);
   Find<Button>("ChatRetry").Visibility=lastFailedSend!=null&&!chatSending?Visibility.Visible:Visibility.Collapsed;
   if(chatSending)return;
   Find<TextBlock>("ChatStatusText").Text=chatStatusError!=""?chatStatusError:(IsThreadBusy(st)?"智能体正在处理，可继续输入下一条消息排队…":"直接输入消息或指令，按 Enter 发送。");
  }

  FrameworkElement BuildChatMessageCard(Dictionary<string,object> m,string role,string text,string mState){
   bool isUser=role=="user",isSys=role=="system";
   var card=new Border{
    CornerRadius=new CornerRadius(13),
    Padding=new Thickness(13,10,13,10),
    Margin=isUser?new Thickness(34,4,0,8):(isSys?new Thickness(8,4,8,8):new Thickness(0,4,12,8)),
    Background=Brush(isUser?"#281B1C":(isSys?"#101724":"#111827")),
    BorderBrush=Brush(isUser?"#5C352C":(isSys?"#223049":"#26344B")),
    BorderThickness=new Thickness(1)
   };
   var inner=new StackPanel();
   var head=new Grid{Margin=new Thickness(0,0,0,5)};
   head.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1,GridUnitType.Star)});
   head.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
   var roleStack=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
   roleStack.Children.Add(new Ellipse{Width=6,Height=6,Fill=Brush(isUser?"#FF7452":(role=="assistant"?"#38E8C6":"#64748B")),VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(0,0,6,0)});
   roleStack.Children.Add(new TextBlock{
    Text=isUser?"你":(role=="assistant"?Find<TextBlock>("ChatAgentName").Text:"系统提示"),
    FontSize=11.2,FontWeight=FontWeights.SemiBold,
    Foreground=Brush(isUser?"#FDBA9A":(role=="assistant"?"#5EEAD4":"#94A3B8")),
    VerticalAlignment=VerticalAlignment.Center
   });
   head.Children.Add(roleStack);
   if((role=="assistant"||isUser)&&text!=""){
    var copyBtn=new Button{Content=isUser?"复制":"复制全文",Padding=new Thickness(8,2,8,2),MinHeight=21,FontSize=11,Background=Brush(isUser?"#33201F":"#192233"),BorderBrush=Brush(isUser?"#5C352C":"#2E3B52")};
    AutomationProperties.SetName(copyBtn,isUser?"复制我发送的消息":"复制智能体回复全文");
    string copyVal=text;bool capUser=isUser;
    copyBtn.Click+=(s,e)=>{try{Clipboard.SetText(copyVal);copyBtn.Content="已复制 ✓";Notice(capUser?"已复制你发送的消息。":"已复制智能体回复内容。");}catch(Exception ex){DesktopLog.Write("clipboard",ex);Notice("剪贴板暂时被其他程序占用，请稍后再试。",true);}};
    Grid.SetColumn(copyBtn,1);
    head.Children.Add(copyBtn);
   }
   inner.Children.Add(head);
   inner.Children.Add(BuildRichMessageBody(text,isSys));
   var mMeta=Data.Child(m,"metadata");
   if(mMeta!=null&&mMeta.ContainsKey("attachments")){
    var attWrap=new WrapPanel{Orientation=Orientation.Horizontal,Margin=new Thickness(0,6,0,0)};
    string capMsgId=Data.Text(m,"id");
    foreach(var att in Data.Rows(mMeta,"attachments")){
     string aName=Data.Text(att,"name");
     int aIdx=(int)Data.Num(att,"idx");
     bool isImg=Data.Flag(att,"is_image");
     var attBtn=new Button{
      Content=(isImg?"🖼 ":"📎 ")+ClipText(aName==""?"附件":aName,22)+" · 打开",
      Padding=new Thickness(9,3,9,3),MinHeight=24,FontSize=11,Margin=new Thickness(0,2,6,2),
      Background=Brush("#131C2E"),BorderBrush=Brush("#2D4263"),Foreground=Brush("#93C5FD")
     };
     string capName=aName;int capIdx=aIdx;
     attBtn.Click+=async(s,e)=>{
      attBtn.IsEnabled=false;
      try{
       var dl=await ExchangeBg(new Dictionary<string,object>{{"action","portal.download_attachment"},{"conversation_id",selectedConvId},{"message_id",capMsgId},{"idx",capIdx},{"name",capName}});
       string sp=Data.Text(dl,"saved_path");
       if(Data.Flag(dl,"ok")&&sp!=""&&File.Exists(sp)){
        System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(sp){UseShellExecute=true});
        Notice("已下载并打开附件："+System.IO.Path.GetFileName(sp));
       }else Notice("下载附件未成功："+Data.Text(dl,"message"),true);
      }catch(Exception ex){DesktopLog.Write("portal.download_attachment",ex);Notice("暂时无法打开附件。",true);}
      finally{attBtn.IsEnabled=true;}
     };
     attWrap.Children.Add(attBtn);
    }
    if(attWrap.Children.Count>0)inner.Children.Add(attWrap);
   }
   string stateCn=MessageStateChinese(mState,isUser);
   if(stateCn!=""){
    inner.Children.Add(new TextBlock{Text=stateCn,FontSize=11,Foreground=Brush(mState=="canceled"||mState=="failed"?"#F59E0B":"#94A3B8"),Margin=new Thickness(0,4,0,0)});
   }
   card.Child=inner;
   return card;
  }

  FrameworkElement BuildChatEmptyState(){
   var wrap=new StackPanel();
   wrap.Children.Add(new TextBlock{Text="直接输入你要让对端智能体办理的事项。长短任务由智能体自行判断，支持 Markdown 代码卡片、LaTeX 公式渲染与左侧自由拖拽调宽。",Foreground=Brush("#8B96AB"),FontSize=12,LineHeight=19,Margin=new Thickness(4,10,4,10)});
   string[] presets=new[]{"现在有啥未完成的事项？","汇报当前工作目录与环境状态","检查最近改动并汇报进展"};
   for(int i=0;i<presets.Length;i++){
    string preset=presets[i];
    var pb=new Button{Content=preset,Margin=new Thickness(4,4,4,4),Padding=new Thickness(11,6,11,6),MinHeight=30,FontSize=12,HorizontalAlignment=HorizontalAlignment.Left,Background=Brush("#121826"),BorderBrush=Brush("#283246")};
    pb.Click+=(s,e)=>{var box=Find<TextBox>("ChatInput");box.Text=preset;box.Focus();box.CaretIndex=preset.Length;};
    wrap.Children.Add(pb);
   }
   return wrap;
  }

  FrameworkElement BuildChatLiveCard(Dictionary<string,object> thread,string st,Dictionary<string,object> prog,List<Dictionary<string,object>> stepList){
   var live=new Border{CornerRadius=new CornerRadius(12),Padding=new Thickness(12,9,12,10),Margin=new Thickness(0,6,0,6),Background=Brush("#0E1A2B"),BorderBrush=Brush("#2B7CB3"),BorderThickness=new Thickness(1)};
   var lp=new StackPanel();
   lp.Children.Add(new ProgressBar{Height=2.2,IsIndeterminate=true,Foreground=Brush("#38E8C6"),Background=Brush("#132338"),BorderThickness=new Thickness(0),Margin=new Thickness(0,0,0,7)});
   var act=prog!=null?Data.Child(prog,"activity"):null;
   string label=act!=null?Data.Text(act,"label"):(prog!=null?Data.Text(prog,"label"):"");
   if(label=="")label=st=="sending"||st=="submitted"?"正在投递并唤醒智能体…":"智能体正在执行…";
   var lhead=new Grid();
   lhead.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1,GridUnitType.Star)});
   lhead.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
   lhead.Children.Add(new TextBlock{Text="● "+label,FontSize=12.5,FontWeight=FontWeights.SemiBold,Foreground=Brush("#38E8C6"),VerticalAlignment=VerticalAlignment.Center,TextTrimming=TextTrimming.CharacterEllipsis});
   if(Data.Flag(thread,"can_cancel")){
    var cancelBtn=new Button{Content="停止",Padding=new Thickness(9,2,9,2),MinHeight=24,FontSize=11,Background=Brush("#29171B"),BorderBrush=Brush("#991B1B"),Foreground=Brush("#FCA5A5")};
    cancelBtn.Click+=async(s,e)=>{
     cancelBtn.IsEnabled=false;
     try{
      var r=await ExchangeBg(new Dictionary<string,object>{{"action","portal.cancel"},{"conversation_id",selectedConvId}});
      if(ResultFailed(r)){string msg=Data.Text(r,"message");SetChatError("停止请求未成功"+(msg==""?"":"："+msg)+"。可稍后再点「停止」。");cancelBtn.IsEnabled=true;}
      else chatStatusError="";
     }catch(Exception ex){DesktopLog.Write("portal.cancel",ex);SetChatError("停止请求未送达，请检查网络后再点「停止」，或点「刷新」核对状态。");cancelBtn.IsEnabled=true;}
     await PollCurrentChat(false);
    };
    Grid.SetColumn(cancelBtn,1);
    lhead.Children.Add(cancelBtn);
   }
   lp.Children.Add(lhead);
   if(prog!=null){
    string wsLive=Data.Text(prog,"workspace_name");
    if(wsLive!="")lp.Children.Add(new TextBlock{Text="📁 工作目录："+wsLive,FontSize=11,Foreground=Brush("#94A3B8"),Margin=new Thickness(0,3,0,0)});
    if(stepList.Count>0){
     var stepStack=new StackPanel();
     for(int si=0;si<stepList.Count;si++){
      var step=stepList[si];
      bool isLatest=si==stepList.Count-1;
      string sLabel=Data.Text(step,"label"),sDet=CleanStepDetail(Data.Text(step,"detail"));
      stepStack.Children.Add(new TextBlock{
       Text=(isLatest?"  ▸ ":"  · ")+sLabel+(sDet==""?"":" — "+ClipText(sDet,48)),
       FontSize=11.5,
       FontWeight=isLatest?FontWeights.SemiBold:FontWeights.Normal,
       Foreground=Brush(isLatest?"#6EE7D8":"#CBD5E1"),
       Margin=new Thickness(0,3,0,0),
       TextTrimming=TextTrimming.CharacterEllipsis
      });
     }
     var stepSv=new ScrollViewer{MaxHeight=148,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,Margin=new Thickness(0,4,0,0),Content=stepStack};
     stepSv.Loaded+=(s,e)=>stepSv.ScrollToEnd();
     lp.Children.Add(stepSv);
    }
    string preview=Data.Text(prog,"preview");
    if(preview!=""){
     var pvEl=BuildRichMessageBody(preview,true);
     pvEl.Margin=new Thickness(0,6,0,0);
     lp.Children.Add(pvEl);
    }
   }
   live.Child=lp;
   return live;
  }

  FrameworkElement BuildChatTraceCard(Dictionary<string,object> trace){
   string tModel=Data.Text(trace,"model"),tEff=Data.Text(trace,"reasoning_effort"),tWs=Data.Text(trace,"workspace_name");
   string modelTag=tModel!=""?(" · "+tModel+(tEff!=""?"/"+EffortChinese(tEff):"")):(tEff!=""?(" · "+EffortChinese(tEff)+"推理"):"");
   string wsTag=tWs!=""?(" · 📁 "+tWs):"";
   var exp=new Expander{
    Header=String.Format("查看本轮执行轨迹（耗时 {0:0.0}s{1}{2}{3}）",Data.Num(trace,"elapsed_s"),wsTag,modelTag,Data.Flag(trace,"session_reused")?" · 原生会话复用":""),
    Foreground=Brush("#94A3B8"),FontSize=11.5,Margin=new Thickness(2,2,2,8)
   };
   var tp=new StackPanel{Margin=new Thickness(8,4,0,4)};
   foreach(var step in Data.Rows(trace,"steps")){
    string sLabel=Data.Text(step,"label"),sDet=CleanStepDetail(Data.Text(step,"detail"));
    tp.Children.Add(new TextBlock{Text="· "+sLabel+(sDet==""?"":" — "+ClipText(sDet,56)),FontSize=11.5,Foreground=Brush("#CBD5E1"),Margin=new Thickness(0,2,0,0)});
   }
   exp.Content=tp;
   return exp;
  }

  static bool ResultFailed(Dictionary<string,object> r){
   if(r==null)return true;
   string state=Data.Text(r,"state");
   return state=="error"||state=="failed"||(r.ContainsKey("ok")&&!Data.Flag(r,"ok"));
  }

  void RenderChatThread(Dictionary<string,object> thread){
   currentThread=thread;
   string st=Data.Text(thread,"state");
   string mode=Data.Text(thread,"continuation_mode");
   var stats=Data.Child(thread,"session_stats");
   string meta="直接对话 · 在线";
   if(mode=="native_session")meta+=" · 原生会话复用";
   if(stats!=null&&stats.ContainsKey("cache_hit_pct")&&Data.Num(stats,"cache_hit_pct")>0)meta+=String.Format(" · 缓存命中 {0}%",Math.Round(Data.Num(stats,"cache_hit_pct"),1));
   Find<TextBlock>("ChatAgentMeta").Text=meta;

   string agentName=Find<TextBlock>("ChatAgentName").Text;
   string sig=Data.Json.Serialize(thread)+"\u0001"+agentName;
   if(sig==lastRenderedChatKey){UpdateChatControls(st);return;}
   lastRenderedChatKey=sig;

   var msgsPanel=Find<StackPanel>("ChatMessages");
   var sv=Find<ScrollViewer>("ChatScroll");
   string convId=Data.Text(thread,"id");
   bool convChanged=convId!=chatCacheConvId;
   if(convChanged){chatItemCache.Clear();chatItemSig.Clear();chatCacheConvId=convId;msgsPanel.Children.Clear();}
   // Only follow new output when the reader is already at (or within ~40px of) the bottom.
   bool stick=convChanged||forceChatScroll||sv.ScrollableHeight-sv.VerticalOffset<=40.0;
   forceChatScroll=false;

   var desired=new List<FrameworkElement>();
   var keys=new HashSet<string>();
   int msgCount=0,index=0;
   foreach(var m in Data.Rows(thread,"messages")){
    index++;
    string role=Data.Text(m,"role"),text=Data.Text(m,"text"),mState=Data.Text(m,"state");
    if((role=="assistant"||role=="system")&&text.TrimStart().StartsWith("TASKD "))continue;
    if(role=="system"&&mState=="canceling"&&(st=="canceled"||st=="cancelled"||st=="completed")){
     text="任务已按请求停止。";
     mState="canceled";
    }
    msgCount++;
    string mid=Data.Text(m,"id");
    string key="m:"+(mid!=""?mid:"#"+index);
    if(keys.Contains(key))key+="#"+index;
    keys.Add(key);
    var capM=m;string capRole=role,capText=text,capState=mState;
    string itemSig=role+"\u0001"+text+"\u0001"+mState+"\u0001"+Data.Json.Serialize(Data.Child(m,"metadata"))+"\u0001"+agentName;
    desired.Add(ChatItem(key,itemSig,()=>BuildChatMessageCard(capM,capRole,capText,capState)));
   }

   if(msgCount==0){
    keys.Add("empty");
    desired.Add(ChatItem("empty","empty",BuildChatEmptyState));
   }

   // Live scrolling progress card
   var prog=Data.Child(thread,"progress");
   if(IsThreadBusy(st)){
    var stepList=new List<Dictionary<string,object>>();
    if(prog!=null)foreach(var step in Data.Rows(prog,"steps"))stepList.Add(step);
    string liveSig=st+"\u0001"+Data.Flag(thread,"can_cancel")+"\u0001"+Data.Json.Serialize(prog);
    var capThread=thread;var capProg=prog;string capSt=st;
    keys.Add("live");
    desired.Add(ChatItem("live",liveSig,()=>BuildChatLiveCard(capThread,capSt,capProg,stepList)));
    if(stepList.Count>lastDesktopStepCount&&currentGraph!=null&&page=="Network"){
     lastDesktopStepCount=stepList.Count;
     DrawGraphCanvas();
    }
   }else if(lastDesktopStepCount>0){
    lastDesktopStepCount=0;
    if(currentGraph!=null&&page=="Network")DrawGraphCanvas();
   }

   // Completed trace card
   var trace=Data.Child(thread,"last_trace");
   if(!IsThreadBusy(st)&&trace!=null&&Data.Num(trace,"elapsed_s")>0){
    var capTrace=trace;
    keys.Add("trace");
    desired.Add(ChatItem("trace",Data.Json.Serialize(trace),()=>BuildChatTraceCard(capTrace)));
   }

   // Reconcile: keep unchanged elements in place, insert/replace only what changed.
   for(int i=0;i<desired.Count;i++){
    var el=desired[i];
    if(i<msgsPanel.Children.Count&&Object.ReferenceEquals(msgsPanel.Children[i],el))continue;
    int at=msgsPanel.Children.IndexOf(el);
    if(at>=0)msgsPanel.Children.RemoveAt(at);
    else{var owner=el.Parent as Panel;if(owner!=null)owner.Children.Remove(el);}
    msgsPanel.Children.Insert(i,el);
   }
   while(msgsPanel.Children.Count>desired.Count)msgsPanel.Children.RemoveAt(msgsPanel.Children.Count-1);
   foreach(string stale in new List<string>(chatItemCache.Keys))if(!keys.Contains(stale)){chatItemCache.Remove(stale);chatItemSig.Remove(stale);}

   // Queued messages bar
   var qPanel=Find<StackPanel>("ChatQueuePanel");
   qPanel.Children.Clear();
   int qCount=0;
   foreach(var q in Data.Rows(thread,"queued_messages")){
    qCount++;
    string qid=Data.Text(q,"id"),qText=Data.Text(q,"text");
    var row=new Grid{Margin=new Thickness(0,2,0,2)};
    row.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(1,GridUnitType.Star)});
    row.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
    row.Children.Add(new TextBlock{Text="排队中: "+ClipText(qText,28),FontSize=11.5,Foreground=Brush("#FCD34D"),VerticalAlignment=VerticalAlignment.Center});
    var rm=new Button{Content="移除",Padding=new Thickness(7,2,7,2),MinHeight=22,FontSize=11};
    AutomationProperties.SetName(rm,"移除排队消息 "+ClipText(qText,20));
    string capQText=qText;
    rm.Click+=async(s,e)=>{
     if(!Confirm("确定要从队列中移除这条消息吗？\n\n「"+ClipText(capQText,60)+"」\n\n移除后智能体不会再处理它。","移除排队消息"))return;
     rm.IsEnabled=false;
     try{
      var r=await ExchangeBg(new Dictionary<string,object>{{"action","portal.cancel_queued"},{"conversation_id",selectedConvId},{"message_id",qid}});
      if(ResultFailed(r)){string msg=Data.Text(r,"message");SetChatError("移除排队消息未成功"+(msg==""?"":"："+msg)+"。");rm.IsEnabled=true;}
     }catch(Exception ex){DesktopLog.Write("portal.cancel_queued",ex);SetChatError("移除排队消息的请求未送达，请稍后重试。");rm.IsEnabled=true;}
     await PollCurrentChat(false);
    };
    Grid.SetColumn(rm,1);
    row.Children.Add(rm);
    qPanel.Children.Add(row);
   }
   qPanel.Visibility=qCount>0?Visibility.Visible:Visibility.Collapsed;

   UpdateChatControls(st);
   if(stick)sv.ScrollToEnd();
  }

  void RenderStagedChatFiles(){
   var wrap=Find<WrapPanel>("ChatStagedFiles");
   wrap.Children.Clear();
   if(stagedChatFiles.Count==0){wrap.Visibility=Visibility.Collapsed;return;}
   for(int i=0;i<stagedChatFiles.Count;i++){
    string fp=stagedChatFiles[i];
    int capIdx=i;
    var chip=new Button{
     Content="📎 "+ClipText(System.IO.Path.GetFileName(fp),20)+"  ✕",
     Padding=new Thickness(8,2,8,2),MinHeight=23,FontSize=11,Margin=new Thickness(0,0,6,4),
     Background=Brush("#132030"),BorderBrush=Brush("#2E5372"),Foreground=Brush("#BAE6FD")
    };
    chip.Click+=(s,e)=>{if(capIdx>=0&&capIdx<stagedChatFiles.Count){stagedChatFiles.RemoveAt(capIdx);RenderStagedChatFiles();}};
    wrap.Children.Add(chip);
   }
   wrap.Visibility=Visibility.Visible;
  }

  void StageChatFilePaths(IEnumerable<string> paths){
   long existingBytes=0;
   for(int i=0;i<stagedChatFiles.Count;i++)if(File.Exists(stagedChatFiles[i]))existingBytes+=new FileInfo(stagedChatFiles[i]).Length;
   foreach(string p in paths){
    if(String.IsNullOrWhiteSpace(p)||!File.Exists(p))continue;
    if(stagedChatFiles.Count>=4){Notice("单条消息最多添加 4 个附件。",true);break;}
    long len=new FileInfo(p).Length;
    if(existingBytes+len>2100000){Notice("单次发送附件总大小请控制在 2 MB 以内。",true);break;}
    existingBytes+=len;
    stagedChatFiles.Add(p);
   }
   RenderStagedChatFiles();
  }

  void PickChatAttachments(){
   using(var dlg=new System.Windows.Forms.OpenFileDialog()){
    dlg.Title="选择发送给智能体的图片或文件";
    dlg.Multiselect=true;
    dlg.Filter="常用图片与文本|*.png;*.jpg;*.jpeg;*.webp;*.gif;*.txt;*.md;*.json;*.csv;*.py;*.js;*.log;*.pdf;*.zip|所有文件|*.*";
    if(dlg.ShowDialog()==System.Windows.Forms.DialogResult.OK){
     StageChatFilePaths(dlg.FileNames);
    }
   }
  }

  void OnChatPanelDrop(object sender,DragEventArgs e){
   if(e.Data.GetDataPresent(DataFormats.FileDrop)){
    var files=e.Data.GetData(DataFormats.FileDrop) as string[];
    if(files!=null&&files.Length>0)StageChatFilePaths(files);
   }
  }

  void OnChatInputPaste(object sender,DataObjectPastingEventArgs e){
   try{
    if(Clipboard.ContainsImage()){
     var bmp=Clipboard.GetImage();
     if(bmp!=null){
      string pasteDir=System.IO.Path.Combine(runtime.Persistent,"paste-cache");
      Directory.CreateDirectory(pasteDir);
      string dest=System.IO.Path.Combine(pasteDir,"screenshot_"+DateTime.Now.ToString("HHmmss_fff")+".png");
      var enc=new System.Windows.Media.Imaging.PngBitmapEncoder();
      enc.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(bmp));
      using(var fs=new FileStream(dest,FileMode.Create,FileAccess.Write))enc.Save(fs);
      StageChatFilePaths(new[]{dest});
      e.CancelCommand();
     }
    }
   }catch{}
  }

  async Task<bool> SendChatMessage(){
   if(chatSending||selectedConvId=="")return false;
   var box=Find<TextBox>("ChatInput");
   string text=box.Text.Trim();
   if(text==""&&stagedChatFiles.Count==0)return false;
   string st=Data.Text(currentThread,"state");
   bool queueMode=IsThreadQueueable(st);
   var sendReq=new Dictionary<string,object>{{"action","portal.send"},{"conversation_id",selectedConvId},{"text",text},{"idempotency_key",Guid.NewGuid().ToString("N")},{"queue",queueMode}};
   if(stagedChatFiles.Count>0)sendReq["file_paths"]=new List<string>(stagedChatFiles);
   if(selectedAgentId!=""&&Find<Border>("ChatModelBar").Visibility==Visibility.Visible){
    if(agentWorkspacePref.ContainsKey(selectedAgentId)&&agentWorkspacePref[selectedAgentId]!="")sendReq["workspace"]=agentWorkspacePref[selectedAgentId];
    if(agentProfilePref.ContainsKey(selectedAgentId)&&agentProfilePref[selectedAgentId]!="")sendReq["profile"]=agentProfilePref[selectedAgentId];
    if(agentModelPref.ContainsKey(selectedAgentId)&&agentModelPref[selectedAgentId]!="")sendReq["model"]=agentModelPref[selectedAgentId];
    if(agentEffortPref.ContainsKey(selectedAgentId)&&agentEffortPref[selectedAgentId]!="")sendReq["reasoning_effort"]=agentEffortPref[selectedAgentId];
   }
   return await SubmitChatRequest(sendReq);
  }

  Task<bool> RetryLastSend(){
   if(lastFailedSend==null||chatSending)return Task.FromResult(false);
   if(Data.Text(lastFailedSend,"conversation_id")!=selectedConvId){lastFailedSend=null;Find<Button>("ChatRetry").Visibility=Visibility.Collapsed;return Task.FromResult(false);}
   var req=new Dictionary<string,object>(lastFailedSend);
   // An unconfirmed send keeps its idempotency key so the portal can de-duplicate it; a rejected one gets a fresh key.
   if(!lastFailedSendUnconfirmed)req["idempotency_key"]=Guid.NewGuid().ToString("N");
   req["queue"]=IsThreadQueueable(Data.Text(currentThread,"state"));
   return SubmitChatRequest(req);
  }

  async Task<bool> SubmitChatRequest(Dictionary<string,object> sendReq){
   var box=Find<TextBox>("ChatInput");
   bool queueMode=Data.Flag(sendReq,"queue");
   chatSending=true;
   Find<Button>("ChatSend").IsEnabled=false;
   Find<Button>("ChatRetry").Visibility=Visibility.Collapsed;
   chatStatusError="";
   Find<TextBlock>("ChatStatusText").Text=queueMode?"正在加入队列…":"正在建立通道并发送指令…";
   try{
    var res=await ExchangeBg(sendReq);
    if(Data.Flag(res,"ok")){
     lastFailedSend=null;lastFailedSendUnconfirmed=false;
     if(box.Text.Trim()==Data.Text(sendReq,"text")){
      box.Text="";
      stagedChatFiles.Clear();
      RenderStagedChatFiles();
     }
     forceChatScroll=true;
     var thread=Data.Child(res,"thread");
     if(thread!=null){RenderChatThread(thread);SyncChatTimer(thread);}
     if(currentGraph!=null&&page=="Network")DrawGraphCanvas();
     return true;
    }
    lastFailedSend=sendReq;lastFailedSendUnconfirmed=false;
    string msg=Data.Text(res,"message");
    SetChatError((msg==""?"消息未发送成功。":msg)+" 可点「重试发送」再次发送。");
    return false;
   }catch(Exception ex){
    DesktopLog.Write("portal.send",ex);
    lastFailedSend=sendReq;lastFailedSendUnconfirmed=true;
    SetChatError("发送结果尚未确认：请先点右上角「刷新」核对是否已送达；如未送达，可点「重试发送」（会沿用同一请求标识，以避免重复投递）。");
    return false;
   }finally{
    chatSending=false;
    if(currentThread!=null)RenderChatThread(currentThread);
    else{Find<Button>("ChatSend").IsEnabled=true;Find<Button>("ChatRetry").Visibility=lastFailedSend!=null?Visibility.Visible:Visibility.Collapsed;}
   }
  }
 }
}
