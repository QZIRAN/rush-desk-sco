Class Rush.Api Extends %CSP.REST
{

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
  <Route Url="/ready" Method="GET" Call="Ready"/>
  <Route Url="/lots" Method="GET" Call="Lots"/>
  <Route Url="/brief" Method="GET" Call="Brief"/>
  <Route Url="/weather" Method="GET" Call="Weather"/>
  <Route Url="/weather/:step" Method="POST" Call="Poll"/>
</Routes>
}

ClassMethod Ready() As %Status
{
    Set %response.ContentType="application/json"
    Write "{""ready"":true}"
    Quit 1
}

ClassMethod Lots() As %Status
{
    Set item=$Get(%request.Data("item",1))
    If $Data(%request.Data("item",2)) Set item=""
    Quit ..Serve("lots",item)
}

ClassMethod Brief() As %Status
{
    Quit ..Serve("brief")
}

ClassMethod Weather() As %Status
{
    Quit ..Serve("weather")
}

ClassMethod Poll(step As %String) As %Status
{
    Lock +^RushDesk("write"):15
    If '$Test {
        Set %response.Status="409 Conflict"
        Write "{""error"":""busy""}"
        Quit 1
    }
    Set result=..Serve("poll",step)
    Lock -^RushDesk("write")
    Quit result
}

ClassMethod Serve(task As %String, arg As %String = "") As %Status
{
    Set %response.ContentType="application/json"
    Do %response.SetHeader("Cache-Control","no-store")
    Try {
        Set reply=##class(Rush.State).Run(task,arg)
        Set code=$Extract(reply,1,3)
        If code=400 Set %response.Status="400 Bad Request"
        If code=404 Set %response.Status="404 Not Found"
        If code=409 Set %response.Status="409 Conflict"
        If code=500 Set %response.Status="500 Internal Server Error"
        Write $Extract(reply,4,*)
    } Catch ex {
        Set %response.Status="500 Internal Server Error"
        Write "{""error"":""iris_dispatch""}"
    }
    Quit 1
}

}
