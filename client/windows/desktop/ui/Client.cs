using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace ANetDesktop {
 public static class DesktopLog {
  static readonly object gate=new object();
  public static string FilePath {get{try{return System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ANetDesktop","logs","desktop.log");}catch{return "";}}}
  public static void Write(string context,Exception error){
   try{
    string path=FilePath;if(path=="")return;
    lock(gate){
     Directory.CreateDirectory(System.IO.Path.GetDirectoryName(path));
     var info=new FileInfo(path);
     if(info.Exists&&info.Length>1048576){string old=path+".1";if(File.Exists(old))File.Delete(old);File.Move(path,old);}
     string text=DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+" ["+context+"] "+(error==null?"":error.GetType().Name+": "+error.Message)+Environment.NewLine;
     File.AppendAllText(path,text,new UTF8Encoding(false));
    }
   }catch{}
  }
  public static string FirstLine(Exception error){
   if(error==null||String.IsNullOrEmpty(error.Message))return "";
   string line=error.Message.Replace("\r","").Split('\n')[0].Trim();
   if(line.StartsWith("{",StringComparison.Ordinal))return "";
   return line.Length>120?line.Substring(0,120)+"…":line;
  }
 }
 public static class Data {
  public static JavaScriptSerializer Json {get{return new JavaScriptSerializer{MaxJsonLength=1048576};}}
  public static string Text(Dictionary<string,object> d,string k){object v;return d!=null&&d.TryGetValue(k,out v)&&v!=null?Convert.ToString(v):"";}
  public static bool Flag(Dictionary<string,object> d,string k){object v;return d!=null&&d.TryGetValue(k,out v)&&v is bool&&(bool)v;}
  public static double Num(Dictionary<string,object> d,string k){object v;double x;return d!=null&&d.TryGetValue(k,out v)&&v!=null&&Double.TryParse(Convert.ToString(v,System.Globalization.CultureInfo.InvariantCulture),System.Globalization.NumberStyles.Any,System.Globalization.CultureInfo.InvariantCulture,out x)?x:0;}
  public static Dictionary<string,object> Map(object v){return v as Dictionary<string,object>;}
  public static Dictionary<string,object> Child(Dictionary<string,object> d,string k){object v;return d!=null&&d.TryGetValue(k,out v)?Map(v):null;}
  public static IEnumerable<Dictionary<string,object>> Rows(Dictionary<string,object>d,string k){object v;if(d==null||!d.TryGetValue(k,out v)||!(v is IEnumerable)||v is string)yield break;foreach(object x in (IEnumerable)v){var row=Map(x);if(row!=null)yield return row;}}
  public static string Quote(string v){if(v.IndexOfAny(new[]{'"','\r','\n'})>=0)throw new ArgumentException("invalid_path");int n=0;for(int i=v.Length-1;i>=0&&v[i]=='\\';i--)n++;return "\""+v+new string('\\',n)+"\"";}
  public static Dictionary<string,object> Read(string p){return Json.Deserialize<Dictionary<string,object>>(File.ReadAllText(p,Encoding.UTF8));}
 }
 public sealed class RuntimeConfig {
  public string Path,Python,Node,Persistent,Bootstrap,Package,HarnessRoot;
  public static RuntimeConfig Load(string path,string package){var d=Data.Read(path);if(Data.Text(d,"schema")!="anet-desktop-runtime/1")throw new InvalidDataException("runtime_schema_mismatch");var r=new RuntimeConfig{Path=System.IO.Path.GetFullPath(path),Python=Absolute(d,"python_exe"),Node=Absolute(d,"node_root"),Persistent=Absolute(d,"persistent_root"),Package=package,Bootstrap=Data.Text(d,"bootstrap_exe")};r.HarnessRoot=Data.Text(d,"harness_root")==""?System.IO.Path.Combine(package,"harnesses"):Absolute(d,"harness_root");if(r.Bootstrap!="")r.Bootstrap=Absolute(d,"bootstrap_exe");return r;}
  static string Absolute(Dictionary<string,object>d,string k){string p=Data.Text(d,k);if(!System.IO.Path.IsPathRooted(p)||p.IndexOfAny(new[]{'"','\r','\n'})>=0)throw new InvalidDataException("absolute_runtime_path_required");return System.IO.Path.GetFullPath(p);}
 }
 public interface IClient {Dictionary<string,object> Exchange(Dictionary<string,object> request);}
 public sealed class ConfigClient:IClient,IDisposable {
  readonly RuntimeConfig runtime; readonly object gate=new object(); Process worker; StreamWriter workerInput;
  public ConfigClient(RuntimeConfig r){runtime=r;}
  Process StartWorker(bool loop){
   string entry="import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('anet_setup',run_name='__main__')";
   string args="-B -u -X utf8 -c "+Data.Quote(entry)+" "+Data.Quote(runtime.HarnessRoot)+" rpc "+(loop?"--loop ":"")+"--runtime "+Data.Quote(runtime.Path);
   var info=new ProcessStartInfo(runtime.Python,args){UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8,WorkingDirectory=runtime.HarnessRoot};
   info.EnvironmentVariables["PYTHONIOENCODING"]="utf-8";info.EnvironmentVariables["PYTHONUTF8"]="1";info.EnvironmentVariables["PYTHONPATH"]=runtime.HarnessRoot;
   return Process.Start(info);
  }
  void DropWorker(){if(workerInput!=null){try{workerInput.Dispose();}catch{}workerInput=null;}if(worker==null)return;try{if(!worker.HasExited){if(!worker.WaitForExit(1500))worker.Kill();}}catch{}try{worker.Dispose();}catch{}worker=null;}
  public void Dispose(){lock(gate){DropWorker();}}
  public Dictionary<string,object> Exchange(Dictionary<string,object> request){lock(gate){
   for(int attempt=0;attempt<2;attempt++){
    try{
     if(worker==null||worker.HasExited||workerInput==null){DropWorker();worker=StartWorker(true);workerInput=new StreamWriter(worker.StandardInput.BaseStream,new UTF8Encoding(false)){AutoFlush=true,NewLine="\n"};}
     workerInput.WriteLine(Data.Json.Serialize(request));
     string text=worker.StandardOutput.ReadLine();
     if(String.IsNullOrEmpty(text)||text.Length>1048576)throw new InvalidDataException("empty_or_large_response");
     var result=Data.Json.Deserialize<Dictionary<string,object>>(text);
     if(result==null)throw new InvalidDataException("empty_response");
     return result;
    }catch{
     DropWorker();
     if(attempt==1)break;
    }
   }
   using(var p=StartWorker(false)){using(var writer=new StreamWriter(p.StandardInput.BaseStream,new UTF8Encoding(false))){writer.WriteLine(Data.Json.Serialize(request));}Task<string> output=ReadBounded(p.StandardOutput,1048576),error=ReadBounded(p.StandardError,65536);p.WaitForExit();string text=output.GetAwaiter().GetResult();error.GetAwaiter().GetResult();var result=Data.Json.Deserialize<Dictionary<string,object>>(text);if(result==null)throw new InvalidDataException("empty_response");return result;}
  }}
  static async Task<string> ReadBounded(StreamReader reader,int limit){var b=new StringBuilder();var buffer=new char[4096];int n;bool overflow=false;while((n=await reader.ReadAsync(buffer,0,buffer.Length))>0){if(b.Length+n<=limit)b.Append(buffer,0,n);else overflow=true;}if(overflow)throw new InvalidDataException("response_too_large");return b.ToString();}
 }
}
