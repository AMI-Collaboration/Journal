(define (problem turnoncoffeemachine_problem_robot1) 
   (:domain(robot1)) 
   (:objects 
          Robot1 –- Robots 
          CoffeeMachine –- Objects 
          StartingLocation –Objects) 

   (:init 
      [at-location(CoffeeMachine CounterTop)] 
      [InAction(Robots)] 

   ) 

   (:goal 
     [switch-on Robots CoffeeMachine] 

))