using System;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
namespace ANetDesktop {
 public sealed class FakeClient:IClient {
  public bool LoginFailure,ReceiverMissing,UseCrowdedGraph; public string ReceiverStatus="not_enabled";
  public readonly List<Dictionary<string,object>> Requests=new List<Dictionary<string,object>>();
  readonly List<Dictionary<string,object>> chatMessages=new List<Dictionary<string,object>>();
  static string CrowdedGraphJson(){
   return @"{""schema"":""anet-portal-chat/1"",""state"":""ready"",""ok"":true,""portal"":""https://124.222.173.36:8888"",""username"":""admin"",""graph"":{""members"":["
    +@"{""key"":""m_admin"",""name"":""admin"",""is_me"":true,""nodes"":["
     +@"{""id"":""0747232d898eeb2d6013ee85"",""kind"":""agent"",""name"":""看板记录员"",""executor"":""custom"",""status"":""ready"",""receive_ready"":true,""redacted"":false},"
     +@"{""id"":""a2cc42fb3ec71d7346e22ead"",""kind"":""agent"",""name"":""eps 智能体"",""executor"":""codex"",""status"":""ready"",""receive_ready"":true,""redacted"":false,""capabilities"":{""protocol"":""taskd/1"",""models"":{""default_model"":""gpt-6.2-sol"",""default_effort"":""medium"",""efforts"":[""low"",""medium"",""high"",""xhigh""],""available"":[{""id"":""gpt-6.2-sol"",""label"":""GPT-6.2-Sol""},{""id"":""gpt-6.2-astra"",""label"":""GPT-6.2-Astra""}]},""workspaces"":[{""id"":""anet"",""name"":""ANet"",""is_default"":true,""path_hint"":""D:\\ANet Workspace""},{""id"":""epsmcp"",""name"":""EPSMCP"",""is_default"":false,""discovered"":true,""path_hint"":""D:\\Projects\\EPSMCP""}],""profiles"":[{""id"":""codex"",""name"":""Codex"",""harness"":""codex"",""builtin"":true,""default_model"":""gpt-6.2-sol"",""default_effort"":""medium""},{""id"":""claude_code"",""name"":""Claude Code"",""harness"":""claude_code"",""builtin"":true,""default_model"":""claude-sonnet-4-6"",""default_effort"":""medium"",""models"":{""default_model"":""claude-sonnet-4-6"",""default_effort"":""medium"",""efforts"":[""low"",""medium"",""high""],""available"":[{""id"":""claude-sonnet-4-6"",""label"":""claude-sonnet-4-6""}]}}]}},"
     +@"{""id"":""f718b6c6fb1f71e866c75454"",""kind"":""device"",""name"":""yk 的 mac"",""status"":""ready"",""receive_ready"":false,""redacted"":false},"
     +@"{""id"":""d7dcdb7c7495b7f422339e30"",""kind"":""agent"",""name"":""6024 pi"",""executor"":""pi"",""status"":""ready"",""receive_ready"":true,""redacted"":false},"
     +@"{""id"":""57d480f53b3814544475bb07"",""kind"":""agent"",""name"":""华为云"",""executor"":""codex"",""status"":""offline"",""receive_ready"":false,""redacted"":false},"
     +@"{""id"":""d4b75a8c5528cb6475ba8570"",""kind"":""device"",""name"":""SprayBot acceptance"",""status"":""offline"",""receive_ready"":false,""redacted"":false},"
     +@"{""id"":""be1b9ae30a5eae41e221442f"",""kind"":""device"",""name"":""test"",""status"":""offline"",""receive_ready"":false,""redacted"":false},"
     +@"{""id"":""432e08444aeeeb0c78c0a9f9"",""kind"":""device"",""name"":""我的电脑"",""status"":""offline"",""receive_ready"":false,""redacted"":false}"
    +@"]},"
    +@"{""key"":""m_12345"",""name"":""12345"",""is_me"":false,""nodes"":[{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true},{""id"":"""",""kind"":""agent"",""status"":""offline"",""redacted"":true}]},"
    +@"{""key"":""m_baba"",""name"":""babababa"",""is_me"":false,""nodes"":[]},"
    +@"{""key"":""m_chi"",""name"":""池"",""is_me"":false,""nodes"":[{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true},{""id"":"""",""kind"":""agent"",""status"":""offline"",""redacted"":true}]},"
    +@"{""key"":""m_lijia"",""name"":""李佳"",""is_me"":false,""nodes"":[{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true},{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true},{""id"":"""",""kind"":""agent"",""status"":""offline"",""redacted"":true}]},"
    +@"{""key"":""m_peng"",""name"":""彭天宇"",""is_me"":false,""nodes"":[{""id"":"""",""kind"":""agent"",""status"":""offline"",""redacted"":true},{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true}]},"
    +@"{""key"":""m_lu"",""name"":""lu"",""is_me"":false,""nodes"":[]},"
    +@"{""key"":""m_regt"",""name"":""Regt"",""is_me"":false,""nodes"":[{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true},{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true},{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true},{""id"":"""",""kind"":""agent"",""status"":""offline"",""redacted"":true}]},"
    +@"{""key"":""m_jinfan"",""name"":""锦凡"",""is_me"":false,""nodes"":[{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true},{""id"":"""",""kind"":""device"",""status"":""offline"",""redacted"":true}]}"
    +@"],""links"":[{""from"":[""m_admin"",2],""to"":[""m_admin"",0],""live"":true,""refused"":false},{""from"":[""m_chi"",0],""to"":[""m_admin"",0],""live"":false,""refused"":false}]}}";
  }
  public Dictionary<string,object> Exchange(Dictionary<string,object> r){Requests.Add(new Dictionary<string,object>(r));string action=Data.Text(r,"action");
   if(action=="portal.graph"){
    if(UseCrowdedGraph)return Data.Json.Deserialize<Dictionary<string,object>>(CrowdedGraphJson());
    return Data.Json.Deserialize<Dictionary<string,object>>(@"{""schema"":""anet-portal-chat/1"",""state"":""ready"",""ok"":true,""portal"":""https://124.222.173.36:8888"",""username"":""sample-user"",""graph"":{""members"":[{""key"":""m1"",""name"":""sample-user"",""is_me"":true,""nodes"":[{""id"":""aaaaaaaaaaaaaaaaaaaaaaaa"",""kind"":""agent"",""name"":""eps 智能体"",""executor"":""codex"",""status"":""ready"",""receive_ready"":true,""redacted"":false}]},{""key"":""m2"",""name"":""Colleague"",""is_me"":false,""nodes"":[{""id"":""bbbbbbbbbbbbbbbbbbbbbbbb"",""kind"":""agent"",""name"":""看板记录员"",""executor"":""custom"",""status"":""ready"",""receive_ready"":true,""redacted"":false}]}],""links"":[{""from"":[""m1"",0],""to"":[""m2"",0],""live"":true,""refused"":false}]}}");
   }
   if(action=="portal.open_agent_chat"||action=="portal.conversation"){
    string aid=Data.Text(r,"agent_id");if(aid=="")aid="0747232d898eeb2d6013ee85";
    return new Dictionary<string,object>{{"schema","anet-portal-chat/1"},{"state","ready"},{"ok",true},{"conversations",new[]{new Dictionary<string,object>{{"id","cccccccccccccccccccccccccccccccc"},{"agent_id",aid},{"state","completed"}},new Dictionary<string,object>{{"id","dddddddddddddddddddddddddddddddd"},{"agent_id",aid},{"state","completed"}}}},{"thread",new Dictionary<string,object>{{"id","cccccccccccccccccccccccccccccccc"},{"agent_id",aid},{"state","completed"},{"continuation_mode",chatMessages.Count>0?"native_session":"history"},{"session_stats",new Dictionary<string,object>{{"cache_hit_pct",84.4}}},{"messages",new List<Dictionary<string,object>>(chatMessages)},{"queued_messages",new object[0]},{"last_trace",chatMessages.Count>0?new Dictionary<string,object>{{"elapsed_s",1.8},{"session_reused",true},{"steps",new[]{new Dictionary<string,object>{{"kind","command"},{"label","已复用原生会话"},{"detail","读取当前看板未完成事项"}}}}}:null}}}};
   }
   if(action=="portal.send"){chatMessages.Add(new Dictionary<string,object>{{"id","u1"},{"role","user"},{"state","completed"},{"text",Data.Text(r,"text")}});chatMessages.Add(new Dictionary<string,object>{{"id","a1"},{"role","assistant"},{"state","completed"},{"text","## 当前进展汇总\n当前共享看板共有 **2 项重点任务**，核心公式校核 $E = mc^2$：\n\n$$\\frac{\\alpha + \\beta}{\\sqrt{x_1^2 + 1}}$$\n\n1. 客户端连接图与 `RichChatView` 富文本渲染\n2. 跨设备 UTF-8 编码与会话复用联调验收\n\n```python\nprint(\"ok\")\n```"}});return Exchange(new Dictionary<string,object>{{"action","portal.conversation"},{"conversation_id","cccccccccccccccccccccccccccccccc"}});}
   if(action=="config.profiles"){
    return new Dictionary<string,object>{{"schema","anet-client-config/1"},{"ok",true},{"profiles",new[]{
     new Dictionary<string,object>{{"id","codex"},{"name","Codex"},{"harness","codex"},{"harness_label","Codex"},{"builtin",true},{"installed",true},{"enabled",true},{"default_effort","medium"},{"description","本机 Codex 智能体端点"}},
     new Dictionary<string,object>{{"id","claude_code"},{"name","Claude Code"},{"harness","claude_code"},{"harness_label","Claude Code"},{"builtin",true},{"installed",true},{"enabled",true},{"default_effort","medium"},{"description","本机 Claude Code 智能体端点"}},
     new Dictionary<string,object>{{"id","ui-specialist"},{"name","前端交互专员"},{"harness","claude_code"},{"harness_label","Claude Code"},{"builtin",false},{"installed",true},{"enabled",true},{"default_effort","medium"},{"description","负责前端界面与交互实现"}}
    }}};
   }
   if(action=="config.receiver"||action=="account.enable_receiver"){if(ReceiverMissing)return Data.Json.Deserialize<Dictionary<string,object>>(@"{""state"":""error"",""message"":""无法检查接收状态，请稍后刷新。""}");string operation=Data.Text(r,"operation");string state=operation=="prepare"?"prepared":action=="account.enable_receiver"?"testing":ReceiverStatus;return new Dictionary<string,object>{{"state","ready"},{"plan_id",state=="prepared"?"fixture-plan":""},{"receiver",new Dictionary<string,object>{{"state",state},{"ready",state=="ready"},{"detail",state=="prepared"?"条件检查完成，请确认后运行自检。":state=="testing"?"模型自检正在进行，请等待实际结果。":state=="ready"?"此设备可以接收已获账户授权的任务。":"尚未开启接收协作。"}}}};}
   if(action=="account.login"&&LoginFailure)return Data.Json.Deserialize<Dictionary<string,object>>(@"{""state"":""error"",""message"":""账户或密码不正确，请重新输入。"",""account"":{""state"":""needs_attention""},""connection"":{""state"":""needs_attention"",""detail"":""请检查账户和密码。""}}");
   if(action.StartsWith("account."))return Data.Json.Deserialize<Dictionary<string,object>>(@"{""state"":""ready"",""account"":{""url"":""https://124.222.173.36:8888"",""username"":""sample-user"",""state"":""signed_in""},""connection"":{""state"":""connected"",""hub_connected"":true,""portal_paired"":true,""detail"":""设备已连接。前往智能体，配置你常用的软件。""}}");
   return Data.Json.Deserialize<Dictionary<string,object>>(@"{""state"":""ready"",""workspace"":""D:\\ANet Workspace"",""workspaces"":[{""id"":""anet"",""name"":""ANet Workspace"",""path"":""D:\\ANet Workspace"",""is_default"":true,""exists"":true},{""id"":""epsmcp"",""name"":""EPSMCP"",""path"":""D:\\Projects\\EPSMCP"",""is_default"":false,""discovered"":true,""exists"":true}],""agents"":[{""id"":""codex"",""name"":""Codex"",""configured"":true,""detail"":""ANet 配置已保存。请在软件中确认 MCP 连接。""},{""id"":""claude_code"",""name"":""Claude Code"",""state"":""not_configured"",""detail"":""连接后，在 Claude Code 中使用 ANet 工具。""},{""id"":""workbuddy"",""name"":""WorkBuddy"",""state"":""not_configured"",""detail"":""完成配置后，重新打开 WorkBuddy。""},{""id"":""deepseek_harness"",""name"":""DeepSeek Harness"",""state"":""not_configured"",""detail"":""请先在 DeepSeek Harness 中登录。""}],""services"":[{""id"":""node"",""name"":""ANet 连接服务"",""state"":""running"",""detail"":""这台电脑可连接 ANet 网络。""}]}");
  }
 }
 public static class ConfigUiCheck {
  static int count;
  static void Check(bool yes,string name){if(!yes)throw new Exception(name);count++;}
  static T Find<T>(Window w,string n)where T:class{return w.FindName(n)as T;}
  static Button ActionButton(DependencyObject root,string name){var b=root as Button;if(b!=null){string an=System.Windows.Automation.AutomationProperties.GetName(b);if(an==name||an.StartsWith(name+"，",StringComparison.Ordinal))return b;}for(int i=0;i<VisualTreeHelper.GetChildrenCount(root);i++){var found=ActionButton(VisualTreeHelper.GetChild(root,i),name);if(found!=null)return found;}return null;}
  static bool ContainsRawEnglishState(DependencyObject root){
   var tb=root as TextBlock;
   if(tb!=null&&(tb.Text=="canceled"||tb.Text=="canceling"||tb.Text=="completed"))return true;
   for(int i=0;i<VisualTreeHelper.GetChildrenCount(root);i++)if(ContainsRawEnglishState(VisualTreeHelper.GetChild(root,i)))return true;
   return false;
  }
  static bool ContainsRawMarkdownNoise(DependencyObject root){
   var tb=root as TextBlock;
   if(tb!=null&&tb.Text!=null&&(tb.Text.IndexOf("**")>=0||tb.Text.IndexOf("$$")>=0||tb.Text.IndexOf("\\frac")>=0))return true;
   var rtb=root as RichTextBox;
   if(rtb!=null){string rt=new System.Windows.Documents.TextRange(rtb.Document.ContentStart,rtb.Document.ContentEnd).Text;if(rt.IndexOf("**")>=0||rt.IndexOf("$$")>=0||rt.IndexOf("\\frac")>=0)return true;}
   for(int i=0;i<VisualTreeHelper.GetChildrenCount(root);i++)if(ContainsRawMarkdownNoise(VisualTreeHelper.GetChild(root,i)))return true;
   return false;
  }
  static void Shot(Window w,string file){w.UpdateLayout();var b=new RenderTargetBitmap((int)w.ActualWidth,(int)w.ActualHeight,96,96,PixelFormats.Pbgra32);b.Render(w);var e=new PngBitmapEncoder();e.Frames.Add(BitmapFrame.Create(b));using(var stream=File.Create(file))e.Save(stream);}
  static void VerifyRealConfigClientUtf8(string runtimePath){
   string pkg=Directory.GetParent(Path.GetDirectoryName(runtimePath)).FullName;
   var rt=RuntimeConfig.Load(runtimePath,pkg);
   using(var real=new ConfigClient(rt)){
    var r1=real.Exchange(new Dictionary<string,object>{{"action","unknown.utf8_probe"},{"prompt","现在有啥未完成的 · 中文UTF8管道校验"}});
    Check(r1!=null&&Data.Text(r1,"message").IndexOf("codec")<0&&Data.Text(r1,"message").IndexOf("0xcf")<0,"real ConfigClient UTF-8 Chinese roundtrip without codec error");
    var r2=real.Exchange(new Dictionary<string,object>{{"action","portal.graph"}});
    Check(r2!=null&&(Data.Flag(r2,"ok")||Data.Text(r2,"state")=="not_logged_in"),"real ConfigClient second loop request succeeds");
   }
  }
  [STAThread]public static int Main(string[] args){
   string output=args.Length>0?Path.GetFullPath(args[0]):Path.GetFullPath("ui-check");
   string realRuntime=args.Length>1?Path.GetFullPath(args[1]):"";
   Directory.CreateDirectory(output);
   if(realRuntime!=""&&File.Exists(realRuntime))VerifyRealConfigClientUtf8(realRuntime);
   var app=new Application();Window w;using(var stream=typeof(Program).Assembly.GetManifestResourceStream("ANetDesktop.MainWindow.xaml"))w=(Window)XamlReader.Load(stream);w.ShowInTaskbar=false;w.Left=-16000;w.Top=-16000;var fake=new FakeClient();var runtime=new RuntimeConfig{Persistent=output};var view=new Workbench(w,runtime,fake,true);int result=1;
   w.ContentRendered+=async(s,e)=>{try{await Task.Delay(150);await view.RefreshAll();Check(fake.Requests.Count>=2,"startup reads config");foreach(var request in fake.Requests)Check(Data.Text(request,"action")=="account.status"||Data.Text(request,"action")=="config.status"||Data.Text(request,"action")=="config.receiver"||Data.Text(request,"action")=="config.profiles","startup must not create sources or tasks");Check(w.FindName("SubmitTask")==null&&w.FindName("CreateSource")==null,"no dispatch controls");Check(Find<TextBlock>(w,"ConnectionState").Text=="● 设备已连接","account status");
    Check(Find<ComboBox>(w,"ProfileHarnessCombo").Items.Count==3,"profile executor combo lists codex, claude and deepseek");
     Check(Find<ComboBox>(w,"ProfileEffortCombo").Items.Count==5,"profile effort combo lists auto..xhigh");
     Check(Find<TextBlock>(w,"SidebarReceiver").Text!="","sidebar receiver badge rendered");
     foreach(string page in new[]{"Account","Agents","Workspace","Services"}){view.Navigate(page);Check(Find<FrameworkElement>(w,page+"Page").Visibility==Visibility.Visible,"page navigation "+page);Shot(w,Path.Combine(output,page+".png"));}
     Check(Find<StackPanel>(w,"WorkspaceList").Children.Count>=2,"workspace list renders multiple registered and discovered folders");
     Check(Find<Button>(w,"AddWorkspace")!=null,"add workspace button present");
     Check(Find<CheckBox>(w,"UpdateAuto").IsChecked==true,"auto update download enabled by default");
    w.Width=850;w.Height=660;view.Navigate("Agents");w.UpdateLayout();ActionButton(w,"Codex 设为接收协作执行器").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));await Task.Delay(100);Check(Find<FrameworkElement>(w,"ReceiverPanel").Visibility==Visibility.Visible,"receiver prepared panel visible");Check(!fake.Requests.Exists(r=>Data.Text(r,"action")=="account.enable_receiver"),"prepare never enables or calls model");Find<PasswordBox>(w,"ReceiverPassword").Password="discard-on-new-selection";ActionButton(w,"Codex 设为接收协作执行器").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));await Task.Delay(100);Check(Find<PasswordBox>(w,"ReceiverPassword").Password=="","new receiver choice clears password");w.Width=850;w.Height=660;Shot(w,Path.Combine(output,"Receiver-prepared-narrow.png"));w.Width=1080;w.Height=780;Find<PasswordBox>(w,"ReceiverPassword").Password="receiver-fixture-secret";Find<Button>(w,"ReceiverEnable").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));await Task.Delay(100);Check(Find<PasswordBox>(w,"ReceiverPassword").Password=="","receiver enable clears password");Check(fake.Requests.Exists(r=>Data.Text(r,"action")=="account.enable_receiver"&&Data.Flag(r,"confirm")&&Data.Text(r,"plan_id")=="fixture-plan"&&Data.Text(r,"password")=="receiver-fixture-secret"),"receiver explicit confirmed request");Check(Find<TextBlock>(w,"ReceiverState").Foreground.ToString()!="#FF38E8C6","receiver testing not green");Check(Find<FrameworkElement>(w,"ReceiverPanel").Visibility==Visibility.Collapsed,"testing cannot duplicate enable");Check(Find<TextBlock>(w,"NoticeText").Text.IndexOf("receiver-fixture-secret")<0,"receiver password absent from notice");Shot(w,Path.Combine(output,"Receiver-testing.png"));fake.ReceiverStatus="ready";Find<Button>(w,"ReceiverRefresh").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));await Task.Delay(100);Check(Find<TextBlock>(w,"ReceiverState").Foreground.ToString()=="#FF38E8C6","verified receiver ready green");fake.ReceiverMissing=true;Find<Button>(w,"ReceiverRefresh").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));await Task.Delay(100);Check(Find<TextBlock>(w,"ReceiverState").Foreground.ToString()!="#FF38E8C6","receiver failed refresh clears old green");fake.ReceiverMissing=false;
    view.Navigate("Account");Find<TextBox>(w,"Username").Text="test-user";Find<PasswordBox>(w,"Password").Password="fixture-secret";Find<Button>(w,"Login").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));await Task.Delay(100);Check(Find<PasswordBox>(w,"Password").Password=="","password cleared");Check(fake.Requests.Exists(r=>Data.Text(r,"action")=="account.login"&&Data.Text(r,"password")=="fixture-secret"),"login request");
    fake.LoginFailure=true;Find<TextBox>(w,"Username").Text="test-user";Find<PasswordBox>(w,"Password").Password="must-not-appear";Find<Button>(w,"Login").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));await Task.Delay(100);Check(Find<PasswordBox>(w,"Password").Password=="","password cleared after failed login");Check(Find<TextBlock>(w,"NoticeText").Text.IndexOf("must-not-appear")<0,"error notice never contains password");Check(Find<TextBlock>(w,"ConnectionState").Text=="○ 设备尚未连接","failed login not green");Shot(w,Path.Combine(output,"Account-error.png"));int before=fake.Requests.Count;Find<TextBox>(w,"PortalUrl").Text="http://example.invalid";Find<PasswordBox>(w,"Password").Password="fixture-secret";Find<Button>(w,"Login").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));await Task.Delay(50);Check(fake.Requests.Count==before,"HTTP login refused before sending password");Find<PasswordBox>(w,"Password").Clear();Find<TextBox>(w,"PortalUrl").Text="https://124.222.173.36:8888";
    w.Width=850;w.Height=660;view.Navigate("Account");Shot(w,Path.Combine(output,"Account-narrow.png"));Check(Find<TextBox>(w,"PortalUrl").ActualWidth>300,"narrow account layout");

    // 2-member clean map check
    w.Width=1260;w.Height=820;view.Navigate("Network");await Task.Delay(150);
    Check(Find<FrameworkElement>(w,"NetworkPage").Visibility==Visibility.Visible,"network map page visible");
    Check(Find<FrameworkElement>(w,"PageHeader").Visibility==Visibility.Collapsed,"network page hides bulky top header");
    Check(Find<Canvas>(w,"GraphCanvas").Children.Count>5,"graph canvas renders hub members and nodes");
    Shot(w,Path.Combine(output,"Network-map.png"));

    // 9-member, 24-node real production topology check + focus mode + chat workbench
    fake.UseCrowdedGraph=true;
    await view.RefreshGraph(false);
    w.UpdateLayout();
    Check(Find<TextBlock>(w,"GraphSummary").Text.IndexOf("9 位成员")>=0,"9-member summary rendered");
    Shot(w,Path.Combine(output,"Network-map-9members.png"));

    // Clicking sender device gives clear device message (not misleading offline error)
    ActionButton(w,"节点 yk 的 mac").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Check(Find<TextBlock>(w,"NoticeText").Text.IndexOf("已连接的电脑")>=0,"device click explains sender role");

    // Clicking member circle activates Focus Mode ("只看 TA")
    ActionButton(w,"成员 admin").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    w.UpdateLayout();
    Check(Find<FrameworkElement>(w,"GraphFocusBar").Visibility==Visibility.Visible,"member focus bar visible");
    Shot(w,Path.Combine(output,"Network-focus.png"));

    // Return to all members
    Find<Button>(w,"GraphFocusAll").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    w.UpdateLayout();
    Check(Find<FrameworkElement>(w,"GraphFocusBar").Visibility==Visibility.Collapsed,"focus bar collapses on reset");

    // Click online agent on 9-member map -> opens docked ChatPanel + Thread pills + Chinese send
    ActionButton(w,"节点 看板记录员").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    await Task.Delay(150);
    Check(Find<FrameworkElement>(w,"ChatPanel").Visibility==Visibility.Visible,"clicking map node opens chat panel");
    Check(Find<TextBlock>(w,"ChatAgentName").Text=="看板记录员","chat agent header matches clicked node");
    Check(Find<FrameworkElement>(w,"ChatModelBar").Visibility==Visibility.Collapsed,"custom agent hides LLM model selector");
    Check(Find<FrameworkElement>(w,"ChatThreadBar").Visibility==Visibility.Visible,"thread switcher bar visible when multiple threads exist");
    Find<TextBox>(w,"ChatInput").Text="现在有啥未完成的";
    Find<Button>(w,"ChatSend").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    await Task.Delay(150);
    Check(fake.Requests.Exists(r=>Data.Text(r,"action")=="portal.send"&&Data.Text(r,"text")=="现在有啥未完成的"&&Data.Text(r,"idempotency_key")!=""),"chat send RPC invoked with Chinese text");
    Check(Find<TextBox>(w,"ChatInput").Text=="","chat input cleared after send");
     Check(Find<Button>(w,"ChatRetry").Visibility==Visibility.Collapsed,"retry hidden after successful send");
     Check(Find<Button>(w,"ChatRefresh")!=null,"chat header refresh button present");
    Check(Find<StackPanel>(w,"ChatMessages").Children.Count>=2,"chat messages rendered");
    Check(!ContainsRawEnglishState(Find<StackPanel>(w,"ChatMessages")),"no raw English state labels in chat messages");
    Check(!ContainsRawMarkdownNoise(Find<StackPanel>(w,"ChatMessages")),"no raw ** or $$ or LaTeX source noise in rendered chat messages");
    Check(Find<GridSplitter>(w,"ChatSplitter").Visibility==Visibility.Visible,"chat splitter visible when chat open");
    double initialChatW=Find<ColumnDefinition>(w,"ChatColumn").ActualWidth;
    Find<Button>(w,"ChatExpand").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    w.UpdateLayout();
    Check(Find<ColumnDefinition>(w,"ChatColumn").ActualWidth>initialChatW+100,"wide mode expands chat column width");
    Shot(w,Path.Combine(output,"Network-chat-wide.png"));
    Find<Button>(w,"ChatExpand").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    w.UpdateLayout();

    // Click Codex agent ("eps 智能体") -> verifies Workspace + Profile + Model + Reasoning Effort selector bar
    ActionButton(w,"节点 eps 智能体").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    await Task.Delay(150);
    Check(Find<FrameworkElement>(w,"ChatModelBar").Visibility==Visibility.Visible,"codex agent shows model and effort selector bar");
    Check(Find<Button>(w,"ChatWorkspaceBtn").Visibility==Visibility.Visible,"multi-workspace agent shows folder selector button");
    Check(Find<Button>(w,"ChatProfileBtn").Visibility==Visibility.Visible,"multi-profile agent shows role profile button");
    Check(Find<Button>(w,"ChatAttach").Visibility==Visibility.Visible,"multimodal file/screenshot attach button visible");
    Check(ActionButton(w,"推理 自动")!=null,"auto reasoning effort pill rendered");
    Find<Button>(w,"ChatWorkspaceBtn").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    ActionButton(w,"目录 EPSMCP · 子项目").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Find<Button>(w,"ChatProfileBtn").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    ActionButton(w,"角色 Claude Code").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    ActionButton(w,"推理 快速").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Find<TextBox>(w,"ChatInput").Text="测试快速推理档位";
    Find<Button>(w,"ChatSend").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    await Task.Delay(150);
    Check(fake.Requests.Exists(r=>Data.Text(r,"action")=="portal.send"&&Data.Text(r,"text")=="测试快速推理档位"&&Data.Text(r,"reasoning_effort")=="low"&&Data.Text(r,"profile")=="claude_code"&&Data.Text(r,"workspace")=="epsmcp"),"chat send forwards selected workspace, profile and reasoning_effort");
    Shot(w,Path.Combine(output,"Network-chat-9members.png"));
    Shot(w,Path.Combine(output,"Network-chat.png"));

    result=0;File.WriteAllText(Path.Combine(output,"checks.json"),Data.Json.Serialize(new{passed=count,failed=0,task_calls=0}));Console.WriteLine("Passed "+count+" WPF checks");
   }catch(Exception error){Console.Error.WriteLine(error);result=1;}finally{app.Shutdown();}};app.Run(w);return result;
  }
 }
}
