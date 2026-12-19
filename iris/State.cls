Class Rush.State Extends %RegisteredObject
{

ClassMethod Put(key As %String, value As %String(MAXLEN = 3641144))
{
    Set ^RushDesk(key)=value
}

ClassMethod Fetch(key As %String) As %String(MAXLEN = 3641144)
{
    Quit $Get(^RushDesk(key))
}

ClassMethod Classify(id As %String, value As %String)
{
    Set ^RushDesk("po",id)=value
}

ClassMethod Outcome(id As %String) As %String
{
    Quit $Get(^RushDesk("po",id),"Excluded")
}

ClassMethod Population(id As %String) As %String
{
    Quit $Select(..Outcome(id)="Excluded":"Future",1:"Due")
}

ClassMethod TimelyPercent(id As %String) As %Numeric
{
    // Each due PO contributes exactly one score. The cube filters out future POs.
    Quit $Select(..Outcome(id)="onTime":100,1:0)
}

ClassMethod Risk(id As %String) As %String
{
    Quit $Select(id="LOC-WARE-001":..Fetch("risk"),1:"Elsewhere")
}

ClassMethod RH(id As %String) As %Integer
{
    Quit $Select(id="LOC-WARE-001":+..Fetch("rh"),1:0)
}

ClassMethod Build(cube As %String) As %Integer
{
    Set sc=##class(%DeepSee.Utils).%BuildCube(cube,0,0)
    If $System.Status.IsError(sc) {
        Set ^RushDesk("buildError")=$System.Status.GetErrorText(sc)
        Quit 0
    }
    Quit 1
}

ClassMethod Run(task As %String, arg As %String = "") As %String(MAXLEN = 3641144) [ Language = python ]
{
    import sys
    if "/rush/app" not in sys.path:
        sys.path.insert(0, "/rush/app")
    import embedded
    return embedded.run(task, arg)
}

}
