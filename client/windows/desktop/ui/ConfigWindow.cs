using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;

namespace ANetDesktop {
 public sealed partial class Workbench {
  readonly Window window;readonly RuntimeConfig runtime;readonly IClient client;readonly bool testing;
  bool busy,closing,accountConnected; bool environmentBusy {get{return busy;}} string page="Account";
  string receiverPlan="";int receiverPolls;System.Windows.Threading.DispatcherTimer receiverTimer;
  string sessionUsername="",portalBaseUrl="";bool receiverReady,receiverKnown,receiverTesting,receiverGaveUp,receiverQuietBusy,agentsConfigured,workspaceChosen,onboardingDismissed;
  System.Windows.Threading.DispatcherTimer receiverStatusTimer;System.Windows.Forms.NotifyIcon trayIcon;
  readonly Dictionary<string,FrameworkElement> pages=new Dictionary<string,FrameworkElement>();
  public Workbench(Window w,RuntimeConfig r,IClient c,bool test=false){window=w;runtime=r;client=c;testing=test;
   foreach(string key in new[]{"Account","Network","Agents","Workspace","Services"}){string target=key;pages[key]=Find<FrameworkElement>(key+"Page");Click("Nav"+key,()=>{Navigate(target);return Task.FromResult(true);});}
   Click("RefreshAll",RefreshAll);Click("OpenNetworkMap",()=>{Navigate("Network");return Task.FromResult(true);});Click("NextAgents",()=>{Navigate("Agents");return Task.FromResult(true);});Click("Login",Login);Click("Logout",()=>Confirm("退出账户后，这台电脑将断开 ANet 网络并停止接收协作任务，直到重新登录。\n\n确定要退出账户吗？","退出账户")?Run(new Dictionary<string,object>{{"action","account.logout"}},ApplyAccount,"正在退出账户…"):Task.FromResult(false));
   Click("SaveWorkspace",()=>SaveWorkspaceEntry(true));
   Click("AddWorkspace",()=>SaveWorkspaceEntry(false));
   Click("BrowseWorkspace",()=>{using(var dialog=new System.Windows.Forms.FolderBrowserDialog()){dialog.Description="选择智能体的项目工作目录";dialog.SelectedPath=Find<TextBox>("WorkspacePath").Text;if(dialog.ShowDialog()==System.Windows.Forms.DialogResult.OK)Find<TextBox>("WorkspacePath").Text=dialog.SelectedPath;}return Task.FromResult(true);});
   Click("Doctor",()=>Run(new Dictionary<string,object>{{"action","config.doctor"}},ApplyDiagnostics,"正在检查连接与组件…"));
   Click("ServiceStart",()=>Service("start"));Click("ServiceStop",()=>Confirm("停止连接服务后，这台电脑会离开 ANet 网络，正在进行的协作任务也可能中断。\n\n确定要停止服务吗？","停止服务")?Service("stop"):Task.FromResult(false));
   Click("ReceiverEnable",EnableReceiver);Click("ReceiverRefresh",RefreshReceiver);
   Click("SidebarReceiverRetry",()=>{receiverGaveUp=false;receiverPolls=0;return QuietReceiverStatus();});
   InitProfileForm();
   Click("ManageInPortal",()=>{OpenPortalManage();return Task.FromResult(true);});
   Click("ProfileAddBtn",SaveNewProfile);
   Click("OnboardingDismiss",()=>{onboardingDismissed=true;UpdateOnboarding();return Task.FromResult(true);});
   Click("OnboardGoLogin",()=>{Navigate("Account");Find<TextBox>("Username").Focus();return Task.FromResult(true);});
   Click("OnboardGoAgents",()=>{Navigate("Agents");return Task.FromResult(true);});
   Click("OnboardGoWorkspace",()=>{Navigate("Workspace");return Task.FromResult(true);});
   Click("OnboardGoReceiver",()=>{Navigate("Agents");window.UpdateLayout();Find<TextBlock>("ReceiverState").BringIntoView();Notice("在下方智能体卡片中点击「设为执行器」，再输入门户密码即可开启接收。");return Task.FromResult(true);});
   Click("UpdateBanner",()=>{if(updateStaged&&!updateBusy){manualUpdateRequested=true;window.Close();}else Navigate("Services");return Task.FromResult(true);});
   if(!test){
    receiverStatusTimer=new System.Windows.Threading.DispatcherTimer{Interval=TimeSpan.FromSeconds(30)};
    receiverStatusTimer.Tick+=async(s,e)=>{if(!closing&&accountConnected&&receiverTimer==null&&!receiverGaveUp)await QuietReceiverStatus();};
    receiverStatusTimer.Start();
    InitTrayIcon();
    CleanPasteCache();
   }
   InitNetworkMap();
   if(!test)InitializeUpdates();else{Find<TextBlock>("UpdateState").Text="测试预览 · 不检查在线更新";Find<Button>("UpdateApply").IsEnabled=false;}
   window.Loaded+=async(s,e)=>{Navigate("Account");await RefreshAll();if(!testing&&accountConnected&&page=="Account"&&!OnboardingNeeded())Navigate("Network");};window.Closing+=OnClosing;Navigate("Account");
  }
  bool Confirm(string message,string title){if(testing)return true;return MessageBox.Show(window,message,"ANet · "+title,MessageBoxButton.YesNo,MessageBoxImage.Warning,MessageBoxResult.No)==MessageBoxResult.Yes;}
  // Device/agent deletion stays on the portal: the desktop's node token must never gain delete power.
  public void OpenPortalManage(){
   string baseUrl=portalBaseUrl!=""?portalBaseUrl:Find<TextBox>("PortalUrl").Text.Trim();Uri uri;
   if(!Uri.TryCreate(baseUrl,UriKind.Absolute,out uri)||(uri.Scheme!="https"&&uri.Scheme!="http")){Notice("尚未配置门户地址，请先在「账户与连接」登录。",true);return;}
   string target=uri.GetLeftPart(UriPartial.Path).TrimEnd('/')+"/#agents";
   try{System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(target){UseShellExecute=true});Notice("已在浏览器打开门户「我的连接」，可在其中管理或删除这台电脑与你的智能体。");}
   catch(Exception ex){DesktopLog.Write("open-portal",ex);Notice("无法打开浏览器，请手动访问："+target,true);}
  }
  void InitProfileForm(){
   var harness=Find<ComboBox>("ProfileHarnessCombo");
   foreach(var pair in new[]{new[]{"codex","Codex"},new[]{"claude_code","Claude Code"},new[]{"deepseek_harness","DeepSeek"}})harness.Items.Add(new ComboBoxItem{Content=pair[1],Tag=pair[0]});
   harness.SelectedIndex=0;
   var effort=Find<ComboBox>("ProfileEffortCombo");
   foreach(string value in new[]{"auto","low","medium","high","xhigh"})effort.Items.Add(new ComboBoxItem{Content=EffortChinese(value),Tag=value});
   effort.SelectedIndex=0;
   Click("ProfileWorkspaceBrowse",()=>{using(var dialog=new System.Windows.Forms.FolderBrowserDialog()){dialog.Description="选择这个角色专属的工作目录";dialog.SelectedPath=Find<TextBox>("ProfileWorkspaceInput").Text;if(dialog.ShowDialog()==System.Windows.Forms.DialogResult.OK)Find<TextBox>("ProfileWorkspaceInput").Text=dialog.SelectedPath;}return Task.FromResult(true);});
  }
  static string ComboValue(ComboBox box,string fallback){var item=box.SelectedItem as ComboBoxItem;return item!=null&&item.Tag is string?(string)item.Tag:fallback;}
  bool OnboardingNeeded(){return !onboardingDismissed&&(!accountConnected||!agentsConfigured||!workspaceChosen||(receiverKnown&&!receiverReady));}
  void UpdateOnboarding(){
   bool receiverOn=receiverReady||receiverTesting;
   Find<FrameworkElement>("OnboardingCard").Visibility=!onboardingDismissed&&(!agentsConfigured||!workspaceChosen||(receiverKnown&&!receiverOn))?Visibility.Visible:Visibility.Collapsed;
   OnboardStep("OnboardStepLogin","OnboardGoLogin","1. 登录账户并连接这台电脑",accountConnected);
   OnboardStep("OnboardStepAgents","OnboardGoAgents","2. 接入智能体（Codex / Claude Code 等）",agentsConfigured);
   OnboardStep("OnboardStepWorkspace","OnboardGoWorkspace","3. 选择工作目录",workspaceChosen);
   OnboardStep("OnboardStepReceiver","OnboardGoReceiver",receiverTesting?"4. 开启接收协作任务（自检进行中）":"4. 开启接收协作任务",receiverOn);
  }
  void OnboardStep(string label,string button,string text,bool done){var t=Find<TextBlock>(label);t.Text=(done?"✓ ":"○ ")+text;t.Foreground=Brush(done?"#38E8C6":"#E9EDF4");Find<Button>(button).Visibility=done?Visibility.Collapsed:Visibility.Visible;}
  async Task<bool> QuietReceiverStatus(){
   if(busy||closing||receiverQuietBusy)return false;receiverQuietBusy=true;
   try{var result=await Task.Run(()=>client.Exchange(new Dictionary<string,object>{{"action","config.receiver"},{"operation","status"}}));ApplyReceiver(result);return true;}
   catch(Exception ex){DesktopLog.Write("config.receiver",ex);receiverKnown=false;UpdateReceiverBadge();return false;}
   finally{receiverQuietBusy=false;}
  }
  void UpdateReceiverBadge(){
   var badge=Find<TextBlock>("SidebarReceiver");string text,color;
   if(!accountConnected){text="○ 未接收任务 · 尚未登录";color="#A7B0C0";}
   else if(receiverGaveUp){text="⚠ 接收自检超时，状态未确认";color="#FFB547";}
   else if(receiverReady){text="● 正在接收任务";color="#38E8C6";}
   else if(receiverTesting){text="◐ 接收自检进行中…";color="#FFB547";}
   else if(!receiverKnown){text="? 接收状态未知";color="#A7B0C0";}
   else {text="○ 未接收任务";color="#A7B0C0";}
   badge.Text=text;badge.Foreground=Brush(color);
   Find<Button>("SidebarReceiverRetry").Visibility=accountConnected&&(receiverGaveUp||!receiverKnown)?Visibility.Visible:Visibility.Collapsed;
   if(trayIcon!=null){try{trayIcon.Text=("ANet · "+text.Substring(2)).Length>63?"ANet":"ANet · "+text.Substring(2);}catch{}}
  }
  void InitTrayIcon(){
   try{
    trayIcon=new System.Windows.Forms.NotifyIcon();
    System.Drawing.Icon icon=null;try{icon=System.Drawing.Icon.ExtractAssociatedIcon(System.Reflection.Assembly.GetEntryAssembly().Location);}catch{}
    trayIcon.Icon=icon??System.Drawing.SystemIcons.Application;trayIcon.Text="ANet · 智能体桌面台";
    var menu=new System.Windows.Forms.ContextMenu();
    menu.MenuItems.Add("打开 ANet",(s,e)=>ShowFromTray());
    menu.MenuItems.Add("接收状态",(s,e)=>{ShowFromTray();Navigate("Agents");});
    menu.MenuItems.Add("退出",(s,e)=>window.Dispatcher.BeginInvoke(new Action(()=>window.Close())));
    trayIcon.ContextMenu=menu;trayIcon.DoubleClick+=(s,e)=>ShowFromTray();trayIcon.Visible=true;
   }catch(Exception ex){DesktopLog.Write("tray",ex);trayIcon=null;}
  }
  void ShowFromTray(){window.Dispatcher.BeginInvoke(new Action(()=>{if(window.WindowState==WindowState.Minimized)window.WindowState=WindowState.Normal;window.Show();window.Activate();}));}
  void DisposeTrayIcon(){if(trayIcon==null)return;try{trayIcon.Visible=false;trayIcon.Dispose();}catch{}trayIcon=null;}
  void CleanPasteCache(){
   try{
    string dir=Path.Combine(runtime.Persistent??"","paste-cache");if(String.IsNullOrEmpty(runtime.Persistent)||!Directory.Exists(dir))return;
    DateTime cutoff=DateTime.Now.AddDays(-7);
    foreach(string file in Directory.GetFiles(dir)){try{if(File.GetLastWriteTime(file)<cutoff)File.Delete(file);}catch{}}
   }catch(Exception ex){DesktopLog.Write("paste-cache",ex);}
  }
  T Find<T>(string name) where T:class{var result=window.FindName(name)as T;if(result==null)throw new InvalidDataException("missing_control:"+name);return result;}
  void Click(string name,Func<Task<bool>> action){Find<Button>(name).Click+=async(s,e)=>await action();}
  static Brush Brush(string color){return (Brush)new BrushConverter().ConvertFromString(color);}
  public void Navigate(string name){page=name;bool net=name=="Network";Find<FrameworkElement>("SettingsScroll").Visibility=net?Visibility.Collapsed:Visibility.Visible;Find<FrameworkElement>("PageHeader").Visibility=net?Visibility.Collapsed:Visibility.Visible;Find<Grid>("MainArea").Margin=net?new Thickness(18,16,18,12):new Thickness(34,28,34,16);foreach(var p in pages)p.Value.Visibility=p.Key==name?Visibility.Visible:Visibility.Collapsed;foreach(string key in pages.Keys){var b=Find<Button>("Nav"+key);b.Background=Brush(key==name?"#201D29":"#00FFFFFF");b.Foreground=Brush(key==name?"#FF9154":"#A7B0C0");}
   string title=name=="Account"?"连接你的设备":name=="Network"?"连接图与智能体工作台":name=="Agents"?"连接智能体":name=="Workspace"?"工作目录":"服务与更新";
   string subtitle=name=="Account"?"登录 ANet，完成这台电脑的网络连接。":name=="Network"?"点击在线智能体即可直接对话，让对端智能体直接帮你办事。":name=="Agents"?"接入后，回到你熟悉的软件里使用 ANet，或由门户/桌面端直接调用。":name=="Workspace"?"登记多个真实项目目录，对话时可随时切换，智能体将直接在目标目录中工作。":"查看连接状态，检查问题并保持版本更新。";
   Find<TextBlock>("PageTitle").Text=title;Find<TextBlock>("PageSubtitle").Text=subtitle;
   if(net)StartNetworkPage();else StopGraphTimer();
  }
  void Notice(string text,bool attention=false){Find<TextBlock>("NoticeText").Text=text;Find<TextBlock>("NoticeText").Foreground=Brush(attention?"#FFB547":"#A7B0C0");}
  void SetBusy(bool value){busy=value;Find<FrameworkElement>("PageContent").IsEnabled=!value;Find<Button>("RefreshAll").IsEnabled=!value;Find<ProgressBar>("BusyIndicator").Visibility=value?Visibility.Visible:Visibility.Collapsed;}
  async Task<bool> Run(Dictionary<string,object> request,Action<Dictionary<string,object>> apply,string progress){if(busy)return false;SetBusy(true);Notice(progress);try{var result=await Task.Run(()=>client.Exchange(request));apply(result);string state=Data.Text(result,"state");bool error=state=="error"||state=="failed"||state=="needs_attention"||(result.ContainsKey("ok")&&!Data.Flag(result,"ok"));string message=Data.Text(result,"message");if(message=="")message=Data.Text(result,"detail_check");if(message=="")message=Data.Text(result,"detail");Notice(message==""?(error?"操作未完成，请查看状态后重试。":"设置已更新。可回到智能体软件继续使用。"):message,error);return !error;}catch(Exception ex){DesktopLog.Write(Data.Text(request,"action"),ex);string cause=DesktopLog.FirstLine(ex);string log=DesktopLog.FilePath;Notice("暂时无法完成操作"+(cause==""?"":"（原因："+cause+"）")+"。请检查服务状态，或运行连接检查。"+(log==""?"":"日志："+log),true);return false;}finally{request.Remove("password");SetBusy(false);}}
  public async Task<bool> RefreshAll(){if(busy)return false;bool a=await Run(new Dictionary<string,object>{{"action","account.status"}},ApplyAccount,"正在检查账户连接…");bool b=await Run(new Dictionary<string,object>{{"action","config.status"}},ApplyConfig,"正在检查智能体与服务…");await RefreshReceiver();await RefreshProfiles();if(a&&b)Notice("状态已更新。");else if(!a)Notice("设备尚未连接。请登录账户，或到「服务与更新」检查。",true);return a&&b;}
  Task<bool> RefreshProfiles(){return Run(new Dictionary<string,object>{{"action","config.profiles"},{"operation","list"}},ApplyProfiles,"正在读取本机角色画像…");}
  async Task<bool> SaveNewProfile(){
   string nm=Find<TextBox>("ProfileNameInput").Text.Trim();
   string pr=Find<TextBox>("ProfilePromptInput").Text.Trim();
   if(nm==""){Notice("请输入新角色的名称（例如：前端交互专员）。",true);return false;}
    string model=Find<TextBox>("ProfileModelInput").Text.Trim(),workspace=Find<TextBox>("ProfileWorkspaceInput").Text.Trim();
    if(model!=""&&!System.Text.RegularExpressions.Regex.IsMatch(model,@"^[A-Za-z0-9._:-]{1,64}$")){Notice("默认模型名称只能包含字母、数字、点、下划线、冒号或连字符（最长 64 个字符）。",true);return false;}
    if(workspace!=""&&!Directory.Exists(workspace)){Notice("指定的专属工作目录不存在，请重新选择。",true);return false;}
    var request=new Dictionary<string,object>{{"action","config.profiles"},{"operation","save"},{"name",nm},{"harness",ComboValue(Find<ComboBox>("ProfileHarnessCombo"),"codex")},{"reasoning_effort",ComboValue(Find<ComboBox>("ProfileEffortCombo"),"auto")},{"role_prompt",pr},{"enabled",true}};
    if(model!="")request["model"]=model;if(workspace!="")request["workspace"]=workspace;
    bool ok=await Run(request,ApplyProfiles,"正在保存角色画像…");
    if(ok){Find<TextBox>("ProfileNameInput").Text="";Find<TextBox>("ProfilePromptInput").Text="";Find<TextBox>("ProfileModelInput").Text="";Find<TextBox>("ProfileWorkspaceInput").Text="";}
   return ok;
  }
  void ApplyProfiles(Dictionary<string,object>d){
   var list=Find<StackPanel>("ProfileList");
   if(!d.ContainsKey("profiles"))return;
   list.Children.Clear();
   int count=0;
   foreach(var row in Data.Rows(d,"profiles")){
    count++;
    string pid=Data.Text(row,"id"),pname=Data.Text(row,"name"),hId=Data.Text(row,"harness"),hlbl=Data.Text(row,"harness_label"),desc=Data.Text(row,"description"),defEff=Data.Text(row,"default_effort"),authHint=Data.Text(row,"auth_hint"),exePath=Data.Text(row,"executable");
    bool isBuiltin=Data.Flag(row,"builtin"),enabled=Data.Flag(row,"enabled"),installed=Data.Flag(row,"installed");
    bool authReady=!row.ContainsKey("auth_ready")||Data.Flag(row,"auth_ready");
    var g=new Grid();
    g.ColumnDefinitions.Add(new ColumnDefinition());
    g.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
    var left=new StackPanel{Margin=new Thickness(0,0,16,0)};
    string statusTag=!installed?"未安装对应软件":(!authReady?"⚠ 已安装 · 待登录账号":(enabled?"● 已就绪":"○ 已停用"));
    string statusHex=!installed?"#8B96AB":(!authReady?"#FFB547":(enabled?"#38E8C6":"#8B96AB"));
    left.Children.Add(Text(pname+"  ·  "+hlbl+(isBuiltin?" (内置端点)":" (角色画像)"),14.5,"#E9EDF4"));
    left.Children.Add(Text(statusTag+"  ·  标识 "+pid+"  ·  "+EffortChinese(defEff==""?"auto":defEff)+"推理",11.5,statusHex));
    if(!authReady&&installed&&authHint!="")left.Children.Add(Text(authHint,11.2,"#FFB547"));
    else if(desc!="")left.Children.Add(Text(desc,11.5,"#A7B0C0"));
    g.Children.Add(left);
    var act=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
    if(installed&&!authReady){
     var authBtn=new Button{Content="去登录",Style=(Style)window.FindResource("GhostPill"),MinWidth=66,Margin=new Thickness(0,0,6,0),Foreground=Brush("#FFB547"),BorderBrush=Brush("#855B22")};
     string capExe=exePath,capHarness=hId;
     authBtn.Click+=(s,e)=>{
      try{
       if(capExe!=""&&File.Exists(capExe)){
        string loginArg=capHarness=="codex"?"login":(capHarness=="claude_code"?"auth login":"");
        System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("cmd.exe","/k \"\""+capExe+"\" "+loginArg+"\""){UseShellExecute=true});
       }else if(!String.IsNullOrEmpty(runtime.Bootstrap)){
        Task.Run(()=>Bootstrap.Exchange(runtime,"authenticate",capHarness));
       }
       Notice("已打开登录终端窗口，完成账号登录后点击右上角「刷新状态」即可生效。");
      }catch{Notice("请在终端运行对应软件完成账号登录。",true);}
     };
     act.Children.Add(authBtn);
    }
    if(installed){
     var toggleBtn=new Button{Content=enabled?"停用":"启用",Style=(Style)window.FindResource("GhostPill"),MinWidth=62};
     string capId=pid;bool nextEn=!enabled;
     toggleBtn.Click+=async(s,e)=>await Run(new Dictionary<string,object>{{"action","config.profiles"},{"operation","toggle"},{"id",capId},{"enabled",nextEn}},ApplyProfiles,"正在更新角色状态…");
     act.Children.Add(toggleBtn);
    }
    if(!isBuiltin){
     var delBtn=new Button{Content="移除",Style=(Style)window.FindResource("GhostPill"),MinWidth=62,Margin=new Thickness(6,0,0,0)};
     string capId=pid;
      string capName=pname;
      delBtn.Click+=async(s,e)=>{if(Confirm("确定要移除角色画像「"+capName+"」吗？\n\n移除后，该角色的职责说明与默认设置将被删除，无法恢复。","移除角色画像"))await Run(new Dictionary<string,object>{{"action","config.profiles"},{"operation","remove"},{"id",capId}},ApplyProfiles,"正在移除角色画像…");};
     act.Children.Add(delBtn);
    }
    Grid.SetColumn(act,1);
    g.Children.Add(act);
    list.Children.Add(new Border{Background=Brush("#0C101A"),BorderBrush=Brush("#242E40"),BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(11),Padding=new Thickness(14,10,14,10),Margin=new Thickness(0,0,0,8),Child=g});
   }
   if(count==0)list.Children.Add(Text("尚未发现本机智能体或自定义角色。",12,"#8B96AB"));
  }
  Task<bool> RefreshReceiver(){return Run(new Dictionary<string,object>{{"action","config.receiver"},{"operation","status"}},ApplyReceiver,"正在检查接收协作设置…");}
  async Task<bool> PrepareReceiver(string harness,string name){Find<PasswordBox>("ReceiverPassword").Clear();receiverPlan="";Find<FrameworkElement>("ReceiverPanel").Visibility=Visibility.Collapsed;Find<TextBlock>("ReceiverSelection").Text="使用 "+name+" 接收协作";bool ok=await Run(new Dictionary<string,object>{{"action","config.receiver"},{"operation","prepare"},{"harness",harness}},ApplyReceiver,"正在检查接收协作的条件…");if(receiverPlan!=""){window.UpdateLayout();Find<Button>("ReceiverEnable").BringIntoView();Find<PasswordBox>("ReceiverPassword").Focus();}return ok;}
  Task<bool> EnableReceiver(){string password=Find<PasswordBox>("ReceiverPassword").Password;Find<PasswordBox>("ReceiverPassword").Clear();if(sessionUsername==""){Notice("请先在「账户与连接」登录门户账户，再开启接收协作。",true);return Task.FromResult(false);}if(receiverPlan==""||password==""){Notice("请先选择执行器，并输入门户密码：开启接收会允许其他成员让这台电脑执行任务，需要再次确认身份。",true);return Task.FromResult(false);}return Run(new Dictionary<string,object>{{"action","account.enable_receiver"},{"plan_id",receiverPlan},{"confirm",true},{"username",sessionUsername},{"password",password}},ApplyReceiver,"正在开启接收协作并启动自检…");}
  void ApplyReceiver(Dictionary<string,object>d){var r=Data.Child(d,"receiver");if(r==null){Find<TextBlock>("ReceiverState").Foreground=Brush("#A7B0C0");string message=Data.Text(d,"message");if(message!="")Find<TextBlock>("ReceiverState").Text=message;if(Data.Text(d,"state")=="error"||Data.Text(d,"state")=="failed"){receiverKnown=false;receiverReady=false;}UpdateReceiverBadge();UpdateOnboarding();return;}
   string rState=Data.Text(r,"state");receiverKnown=rState!=""&&rState!="prepared"?true:receiverKnown;if(rState!="prepared"){receiverReady=rState=="ready"&&Data.Flag(r,"ready");receiverTesting=rState=="testing";}if(rState!="testing")receiverGaveUp=false;string state=Data.Text(r,"state"),detail=Data.Text(r,"detail");Find<TextBlock>("ReceiverState").Text=detail;Find<TextBlock>("ReceiverState").Foreground=Brush(state=="ready"&&Data.Flag(r,"ready")?"#38E8C6":"#A7B0C0");if(state=="prepared"){receiverPlan=Data.Text(d,"plan_id");Find<FrameworkElement>("ReceiverPanel").Visibility=Visibility.Visible;}else if(state=="testing"||Data.Flag(r,"ready")){receiverPlan="";Find<FrameworkElement>("ReceiverPanel").Visibility=Visibility.Collapsed;}if(state=="testing"&&!testing&&receiverTimer==null){receiverPolls=0;receiverGaveUp=false;receiverTimer=new System.Windows.Threading.DispatcherTimer{Interval=TimeSpan.FromSeconds(5)};receiverTimer.Tick+=async(s,e)=>{if(closing){if(receiverTimer!=null)receiverTimer.Stop();receiverTimer=null;return;}if(++receiverPolls>60){if(receiverTimer!=null)receiverTimer.Stop();receiverTimer=null;receiverGaveUp=true;Find<TextBlock>("ReceiverState").Text="接收自检已超过 5 分钟仍未返回结果，已停止自动刷新。可点击「刷新接收状态」或侧栏的「重新检查接收状态」再次确认。";Find<TextBlock>("ReceiverState").Foreground=Brush("#FFB547");Notice("接收自检尚未完成，已停止自动刷新，请稍后手动重新检查。",true);UpdateReceiverBadge();return;}await QuietReceiverStatus();};receiverTimer.Start();}else if(state!="testing"&&receiverTimer!=null){receiverTimer.Stop();receiverTimer=null;}UpdateReceiverBadge();UpdateOnboarding();}
  async Task<bool> Login(){string url=Find<TextBox>("PortalUrl").Text.Trim(),user=Find<TextBox>("Username").Text.Trim(),password=Find<PasswordBox>("Password").Password;Uri uri;if(!Uri.TryCreate(url,UriKind.Absolute,out uri)||uri.Scheme!="https"){Notice("请输入以 https:// 开头的门户地址。",true);return false;}if(user==""||password==""){Notice("请输入账户和密码。",true);return false;}var request=new Dictionary<string,object>{{"action","account.login"},{"url",url},{"portal",url},{"username",user},{"password",password}};Find<PasswordBox>("Password").Clear();bool ok=await Run(request,ApplyAccount,"正在登录并连接这台电脑…");if(ok&&accountConnected){await Run(new Dictionary<string,object>{{"action","config.status"}},ApplyConfig,"正在检查智能体与服务…");await RefreshReceiver();if(OnboardingNeeded()){Navigate("Account");Notice("登录成功。按照上方清单完成剩余几步，即可开始接收与发起协作。");}else if(!testing)Navigate("Network");}return ok;}
  async Task<bool> Service(string op){bool ok=await Run(new Dictionary<string,object>{{"action","config.service"},{"service_id","node"},{"operation",op}},ApplyConfig,op=="start"?"正在启动连接服务…":"正在停止连接服务…");if(ok)await RefreshAll();return ok;}
  void ApplyAccount(Dictionary<string,object>d){var a=Data.Child(d,"account");var c=Data.Child(d,"connection");string state=Data.Text(c,"state");bool ready=Data.Text(d,"state")=="ready"&&Data.Flag(c,"portal_paired")&&Data.Flag(c,"hub_connected");string url=Data.Text(a,"url"),user=Data.Text(a,"username");accountConnected=ready&&user!="";sessionUsername=accountConnected?user:"";if(url!="")portalBaseUrl=url;Find<TextBlock>("ConnectionState").Text=ready?"● 设备已连接":"○ 设备尚未连接";Find<TextBlock>("ConnectionState").Foreground=Brush(ready?"#38E8C6":"#FFB547");Find<TextBlock>("ConnectionDetail").Text=Data.Text(c,"detail");Find<TextBlock>("SidebarStatus").Text=ready?"设备在线":"等待连接";Find<TextBlock>("SidebarStatus").Foreground=Brush(ready?"#38E8C6":"#A7B0C0");if(url!="")Find<TextBox>("PortalUrl").Text=url;if(user!=""||Data.Text(a,"state")=="signed_out")Find<TextBox>("Username").Text=user;Find<TextBlock>("AccountSummary").Text=user==""?"使用门户账户登录即可连接设备。":"当前账户  "+user;Find<Button>("Logout").Visibility=user==""?Visibility.Collapsed:Visibility.Visible;Find<Button>("ManageInPortal").Visibility=user==""?Visibility.Collapsed:Visibility.Visible;Find<Button>("OpenNetworkMap").Visibility=accountConnected?Visibility.Visible:Visibility.Collapsed;if(!accountConnected)ResetNetworkState();UpdateReceiverBadge();UpdateOnboarding();}
  Task<bool> SaveWorkspaceEntry(bool setDefault){
   string p=Find<TextBox>("WorkspacePath").Text.Trim();
   if(p==""){Notice("请先输入或选择项目文件夹路径。",true);return Task.FromResult(false);}
   string nm=Find<TextBox>("WorkspaceNameInput").Text.Trim();
   bool autoChild=Find<CheckBox>("WorkspaceAutoChildren").IsChecked==true;
   var req=new Dictionary<string,object>{{"action","config.workspace"},{"operation","save"},{"path",p},{"set_default",setDefault},{"auto_children",autoChild}};
   if(nm!="")req["name"]=nm;
   return Run(req,d=>{ApplyConfig(d);if(!d.ContainsKey("ok")||Data.Flag(d,"ok")){Find<TextBox>("WorkspaceNameInput").Text="";Find<CheckBox>("WorkspaceAutoChildren").IsChecked=false;}},setDefault?"正在保存默认工作目录…":"正在添加项目工作目录…");
  }
  void RenderWorkspaceList(Dictionary<string,object>d){
   var list=Find<StackPanel>("WorkspaceList");
   list.Children.Clear();
   var rows=new List<Dictionary<string,object>>();
   int regCount=0;
   foreach(var r in Data.Rows(d,"workspaces")){
    rows.Add(r);
    if(!Data.Flag(r,"auto_discovered")&&!Data.Flag(r,"discovered"))regCount++;
   }
   for(int i=0;i<rows.Count;i++)list.Children.Add(BuildWorkspaceRow(rows[i],regCount));
   if(rows.Count==0)list.Children.Add(Text("尚未登记工作目录，请在下方选择或输入项目文件夹路径。",12,"#8B96AB"));
  }
  FrameworkElement BuildWorkspaceRow(Dictionary<string,object>row,int regCount){
   string wid=Data.Text(row,"id"),wnm=Data.Text(row,"name"),wpath=Data.Text(row,"path");
   bool isDef=Data.Flag(row,"is_default"),disc=Data.Flag(row,"auto_discovered")||Data.Flag(row,"discovered"),autoCh=Data.Flag(row,"auto_children");
   bool exists=!row.ContainsKey("exists")||Data.Flag(row,"exists");
   if(wnm=="")wnm=wpath!=""?Path.GetFileName(wpath.TrimEnd('\\','/')):wid;
   if(wnm=="")wnm=wpath;
   var g=new Grid();
   g.ColumnDefinitions.Add(new ColumnDefinition());
   g.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
   var left=new StackPanel{Margin=new Thickness(0,0,16,0)};
   string tags=(isDef?"  ·  默认目录":"")+(disc?"  ·  子项目自动发现":(autoCh?"  ·  已开启子项目发现":""));
   left.Children.Add(Text("📁 "+wnm+tags,14,"#E9EDF4"));
   left.Children.Add(Text(wpath+(exists?"":"  ·  目录当前不存在"),11.5,exists?(isDef?"#38E8C6":"#94A3B8"):"#FFB547"));
   g.Children.Add(left);
   var act=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
   if(wpath!=""&&Directory.Exists(wpath)){
    var openBtn=new Button{Content="打开",Style=(Style)window.FindResource("GhostPill"),MinWidth=56,Margin=new Thickness(0,0,6,0)};
    string capPath=wpath;
    openBtn.Click+=(s,e)=>{try{System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(capPath){UseShellExecute=true});}catch{Notice("无法打开文件夹："+capPath,true);}};
    act.Children.Add(openBtn);
   }
   if(!isDef){
    var defBtn=new Button{Content="设为默认",Style=(Style)window.FindResource("GhostPill"),MinWidth=74,Margin=new Thickness(0,0,6,0)};
    System.Windows.Automation.AutomationProperties.SetName(defBtn,wnm+" 设为默认工作目录");
    string capId=wid,capPath=wpath,capName=wnm;bool capDisc=disc;
    defBtn.Click+=async(s,e)=>{
     var req=capDisc?new Dictionary<string,object>{{"action","config.workspace"},{"operation","save"},{"path",capPath},{"name",capName},{"set_default",true}}:new Dictionary<string,object>{{"action","config.workspace"},{"operation","set_default"},{"id",capId}};
     await Run(req,ApplyConfig,"正在切换默认工作目录…");
    };
    act.Children.Add(defBtn);
   }
   if(!disc&&regCount>1){
    var rmBtn=new Button{Content="移除",Style=(Style)window.FindResource("GhostPill"),MinWidth=58};
    System.Windows.Automation.AutomationProperties.SetName(rmBtn,wnm+" 移除工作目录");
    string capId=wid,capName=wnm;
    rmBtn.Click+=async(s,e)=>{if(Confirm("确定要从工作目录列表中移除「"+capName+"」吗？\n\n磁盘上的原文件夹与代码不会被删除。","移除工作目录"))await Run(new Dictionary<string,object>{{"action","config.workspace"},{"operation","remove"},{"id",capId}},ApplyConfig,"正在移除工作目录…");};
    act.Children.Add(rmBtn);
   }
   Grid.SetColumn(act,1);
   g.Children.Add(act);
   return new Border{Background=Brush("#0C101A"),BorderBrush=Brush(isDef?"#265850":"#242E40"),BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(11),Padding=new Thickness(14,10,14,10),Margin=new Thickness(0,0,0,8),Child=g};
  }
  void ApplyConfig(Dictionary<string,object>d){object raw;if(d.TryGetValue("workspace",out raw)){string path=raw is string?(string)raw:Data.Text(Data.Map(raw),"path");if(path!="")Find<TextBox>("WorkspacePath").Text=path;workspaceChosen=path!="";}
    if(d.ContainsKey("workspaces"))RenderWorkspaceList(d);
    else if(d.ContainsKey("workspace")){string fp=Find<TextBox>("WorkspacePath").Text.Trim();if(fp!=""){var fb=Find<StackPanel>("WorkspaceList");fb.Children.Clear();fb.Children.Add(BuildWorkspaceRow(new Dictionary<string,object>{{"id","default"},{"name",Path.GetFileName(fp.TrimEnd('\\','/'))},{"path",fp},{"is_default",true},{"exists",Directory.Exists(fp)}},1));}}
    if(d.ContainsKey("agents")){var list=Find<StackPanel>("AgentList");list.Children.Clear();bool anyConfigured=false;foreach(var row in Data.Rows(d,"agents")){if(Data.Flag(row,"configured"))anyConfigured=true;list.Children.Add(AgentCard(row));}agentsConfigured=anyConfigured;}
   if(d.ContainsKey("services")){var list=Find<StackPanel>("ServiceList");list.Children.Clear();foreach(var row in Data.Rows(d,"services")){string state=Data.Text(row,"state"),name=Data.Text(row,"name");if(name=="")name=Data.Text(row,"id");var p=new StackPanel{Margin=new Thickness(0,0,0,16)};p.Children.Add(Text(name+"  ·  "+State(state),15,"#E9EDF4"));p.Children.Add(Text(Data.Text(row,"detail"),12,"#A7B0C0"));list.Children.Add(p);}}
    if(d.ContainsKey("checks"))ApplyDiagnostics(d);
    UpdateOnboarding();
   }
  FrameworkElement AgentCard(Dictionary<string,object>row){string id=Data.Text(row,"id"),name=Data.Text(row,"name");if(name=="")name=id;var g=new Grid();g.ColumnDefinitions.Add(new ColumnDefinition());g.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});var p=new StackPanel{Margin=new Thickness(0,0,22,0)};p.Children.Add(Text(name,18,"#E9EDF4"));bool configured=Data.Flag(row,"configured");p.Children.Add(Text(configured?"● 已配置 ANet 接入":State(Data.Text(row,"state")),12,configured?"#38E8C6":"#FFB547"));p.Children.Add(Text(Data.Text(row,"detail"),12,"#A7B0C0"));g.Children.Add(p);var b=new Button{Content=configured?"重新配置":"连接 ANet",VerticalAlignment=VerticalAlignment.Center,MinWidth=106};System.Windows.Automation.AutomationProperties.SetName(b,name+" 连接 ANet");b.Click+=async(s,e)=>{if(await Run(new Dictionary<string,object>{{"action","config.configure_agent"},{"harness",id}},ApplyConfig,"正在为 "+name+" 配置 ANet…"))await RefreshAll();};var actions=new StackPanel{VerticalAlignment=VerticalAlignment.Center};actions.Children.Add(b);var verify=new Button{Content="检测连接",Margin=new Thickness(0,8,0,0),MinWidth=106,IsEnabled=configured};System.Windows.Automation.AutomationProperties.SetName(verify,name+" 检测连接");verify.Click+=async(s,e)=>await Run(new Dictionary<string,object>{{"action","config.verify"},{"harness",id}},value=>{string detail=Data.Text(value,"detail_check");if(detail!="")Notice(detail);},"正在检测 ANet 工具连接…");actions.Children.Add(verify);var receive=new Button{Content="设为执行器",Margin=new Thickness(0,8,0,0),MinWidth=106};System.Windows.Automation.AutomationProperties.SetName(receive,name+" 设为接收协作执行器");receive.Click+=async(s,e)=>await PrepareReceiver(id,name);actions.Children.Add(receive);Grid.SetColumn(actions,1);g.Children.Add(actions);return new Border{Style=(Style)window.FindResource("Card"),Child=g,Margin=new Thickness(0,0,0,14)};}
  static TextBlock Text(string text,double size,string color){return new TextBlock{Text=text,FontSize=size,Foreground=Brush(color),TextWrapping=TextWrapping.Wrap,Margin=new Thickness(0,4,0,4)};}
  static string State(string s){switch(s){case "running":return "运行中";case "ready":case "connected":return "已连接";case "configured":return "已配置";case "unconfigured":return "尚未连接";case "disabled":return "已停用";case "conflict":return "需要检查配置";case "update_available":return "可更新配置";case "stopped":return "已停止";case "missing":case "not_installed":return "尚未安装";case "needs_login":return "请在软件中登录";case "needs_setup":case "not_configured":return "等待配置";case "error":case "failed":return "需要处理";default:return "等待检查";}}
  void ApplyDiagnostics(Dictionary<string,object>d){var lines=new List<string>();foreach(var row in Data.Rows(d,"checks")){string label=Data.Text(row,"name");if(label=="")label=Data.Text(row,"id");lines.Add(label+" · "+State(Data.Text(row,"state"))+"\n"+Data.Text(row,"detail"));}if(lines.Count==0){string message=Data.Text(d,"message");if(message=="")message=Data.Text(d,"detail");lines.Add(message==""?"检查已结束，请查看上方连接状态。":message);}Find<TextBlock>("Diagnostics").Text=String.Join("\n\n",lines);}
  async void OnClosing(object sender,CancelEventArgs e){if(closing)return;e.Cancel=true;if(busy||environmentBusy){Notice("当前设置正在保存，完成后即可关闭。",true);return;}StopNetworkTimers();if(receiverStatusTimer!=null)receiverStatusTimer.Stop();if(receiverTimer!=null){receiverTimer.Stop();receiverTimer=null;}if(!testing)await ApplyPreparedUpdate();closing=true;DisposeTrayIcon();var disp=client as IDisposable;if(disp!=null)disp.Dispose();await window.Dispatcher.InvokeAsync(new Action(()=>window.Close()));}
 }
 public static class Program {
  [STAThread]public static int Main(string[]args){try{string package=AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar);string path=Path.Combine(package,"install","runtime.json");if(args.Length==2&&args[0]=="--runtime")path=Path.GetFullPath(args[1]);else if(args.Length!=0)throw new ArgumentException("invalid_arguments");else if(!File.Exists(path)){package=Directory.GetParent(package).FullName;path=Path.Combine(package,"install","runtime.json");}var runtime=RuntimeConfig.Load(path,package);var app=new Application();Window w;using(var stream=typeof(Program).Assembly.GetManifestResourceStream("ANetDesktop.MainWindow.xaml"))w=(Window)XamlReader.Load(stream);var view=new Workbench(w,runtime,new ConfigClient(runtime));app.Run(w);GC.KeepAlive(view);return 0;}catch(Exception ex){DesktopLog.Write("startup",ex);string cause=DesktopLog.FirstLine(ex);string log=DesktopLog.FilePath;MessageBox.Show("ANet 的安装组件暂时不可用。请重新运行安装程序进行修复。"+(cause==""?"":"\n\n原因："+cause)+(log==""?"":"\n详细日志："+log),"ANet · 需要设置",MessageBoxButton.OK,MessageBoxImage.Information);return 1;}}
 }
}
