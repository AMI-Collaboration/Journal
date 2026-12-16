(define (problem cleandeskarea_problem)
  (:domain robot5)
  (:objects
    robot5 - robot
    deskArea - object
    startinglocation - object
  )
  (:init
    (at robot5 startinglocation)
    inaction(robot5)
    )
  (:goal
    cleaned(deskArea)
  )
)